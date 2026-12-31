"""Local desktop import API. Installed only by the Windows Explorer server."""
from __future__ import annotations

import asyncio
import os
from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field, StrictBool

from . import appconfig, autoimport, manual_browser, mediatools
from .catalog import clean_folder_path


class ScanBody(BaseModel):
    folder: str = Field(min_length=1, max_length=1024)
    hours: int = 24


class Selection(BaseModel):
    id: str = Field(min_length=32, max_length=32)
    title: str = Field(default='', max_length=180)


class ScopeBody(BaseModel):
    owner: str = Field(min_length=1, max_length=32)
    vault: str = Field(min_length=1, max_length=32)


class BrowserBody(ScopeBody):
    folder: str = Field(default='Videos/Imports', min_length=1, max_length=180)


class DeleteBody(ScopeBody):
    scan_id: str = Field(min_length=32, max_length=32)
    items: list[Selection] = Field(min_length=1, max_length=autoimport.MAX_BATCH)


class StartBody(ScopeBody):
    scan_id: str = Field(min_length=32, max_length=32)
    folder: str = Field(min_length=1, max_length=180)
    items: list[Selection] = Field(min_length=1, max_length=autoimport.MAX_BATCH)
    authorized: StrictBool = False
    delete_after_upload: StrictBool = False


def install(app, *, chat_id, spawn, upload_runner, upload_gate, free_name,
            upload_limit, part_size):
    def scope_for(state):
        status = state.service.status()
        user = status.get('user') or {}
        vault = chat_id(state)
        if state.locked or not status.get('authorized') or not user.get('id') or vault is None:
            return None
        return int(user['id']), int(vault)

    def context(request):
        state = request.app.state
        scope = scope_for(state)
        if scope is None:
            raise HTTPException(409, 'Unlock Explorer, sign in and select a vault.')
        queue = getattr(state, 'auto_import_queue', None)
        if queue is None:
            queue = autoimport.ImportQueue(appconfig.HOME / 'auto-import')
            state.auto_import_queue = queue
        inbox = getattr(state, 'auto_import_inbox', None)
        if inbox is None or inbox.scope != scope:
            inbox = autoimport.ManagedInbox(
                appconfig.HOME / 'auto-import' / 'browser-inbox' / f'{scope[0]}-{scope[1]}', scope)
            state.auto_import_inbox = inbox
        return state, scope, queue, inbox

    def running(state):
        task = getattr(state, 'auto_import_worker', None)
        return task is not None and not task.done()

    def check_scope(body, scope):
        if (body.owner, body.vault) != tuple(map(str, scope)):
            raise HTTPException(409, 'The destination account or vault changed. Reopen Auto Downloader.')

    def start_worker(state, queue, scope, inbox=None):
        state.auto_import_worker = spawn(state, autoimport.run_pending(
            state, queue, scope, scope_for=scope_for,
            upload_root=appconfig.CACHE_DIR / 'uploads', part_size=part_size,
            free_name=free_name, upload_runner=upload_runner, upload_gate=upload_gate,
            managed_inbox=inbox if inbox is not None else getattr(state, 'auto_import_inbox', None)))

    def start_browser_monitor(state, queue, scope, inbox, folder):
        state.auto_import_browser_folder = folder
        task = getattr(state, 'auto_import_monitor', None)
        if task is not None and not task.done() and getattr(state, 'auto_import_monitor_scope', None) != (scope, folder):
            task.cancel()
            task = None
        if task is None or task.done():
            def ensure_worker():
                if not running(state) and queue.has_queued(scope):
                    start_worker(state, queue, scope, inbox)
            state.auto_import_monitor_scope = (scope, folder)
            state.auto_import_monitor = spawn(state, autoimport.monitor_browser(
                state, queue, scope, scope_for=scope_for, inbox=inbox, folder=folder,
                max_upload=upload_limit, upload_root=appconfig.CACHE_DIR / 'uploads', part_size=part_size,
                free_name=free_name, upload_runner=upload_runner, upload_gate=upload_gate,
                ensure_worker=ensure_worker))

    preview_gate = asyncio.Semaphore(2)

    @app.get('/api/auto-import/status')
    async def status(request: Request):
        state, scope, queue, inbox = context(request)
        jobs = queue.list(scope)
        for job in jobs:
            transfer = state.service.transfers.get(job.get('transfer_id')) or {}
            if job['state'] == 'uploading':
                job['sent'] = int(transfer.get('sent') or 0)
                job['transfer_state'] = transfer.get('state') or ''
        browser = queue.remember_browser(scope, inbox)
        return {'owner': str(scope[0]), 'vault': str(scope[1]), 'vault_title': (state.service.status().get('vault') or {}).get('title') or 'Current vault',
                'default_folder': str(appconfig.downloads_dir()), 'running': running(state),
                'inbox_scan_id': browser['scan_id'], 'inbox': browser['items'],
                'inbox_activity': inbox.activity(),
                'thumbnail_available': mediatools.tool_path('ffmpeg') is not None,
                'jobs': jobs, 'max_batch': autoimport.MAX_BATCH}

    @app.post('/api/auto-import/browser')
    async def open_browser(body: BrowserBody, request: Request):
        state, scope, queue, inbox = context(request)
        check_scope(body, scope)
        folder = clean_folder_path(body.folder, '')
        if not folder or folder != body.folder.strip():
            raise HTTPException(400, 'Enter a valid destination folder path using / between folders.')
        previous = getattr(state, 'manual_browser_process', None)
        if previous is not None and previous.poll() is None:
            if getattr(state, 'manual_browser_scope', None) != scope:
                raise HTTPException(409, 'Close the existing website browser before changing account or vault.')
            if getattr(state, 'auto_import_browser_folder', folder) != folder:
                raise HTTPException(409, 'Close the existing website browser before changing its destination folder.')
            start_browser_monitor(state, queue, scope, inbox, folder)
            return {'opened': True, 'already_open': True}
        try:
            state.manual_browser_process = manual_browser.launch(inbox=inbox.directory,
                                                                  owner=scope[0], vault=scope[1])
            state.manual_browser_scope = scope
            start_browser_monitor(state, queue, scope, inbox, folder)
        except OSError as exc:
            raise HTTPException(503, 'The website browser could not start.') from exc
        return {'opened': True, 'already_open': False}

    @app.post('/api/auto-import/scan')
    async def scan(body: ScanBody, request: Request):
        state, scope, queue, _inbox = context(request)
        try:
            candidates, limited = await asyncio.to_thread(autoimport.scan_folder, body.folder, body.hours,
                                                          forbidden_root=appconfig.HOME,
                              deletion_root=autoimport.downloads_root() if os.name == 'nt' else None)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc
        if scope_for(state) != scope:
            raise HTTPException(409, 'The active vault changed during the scan. Scan again.')
        uploaded = []
        if os.name == 'nt':
            candidates, uploaded = await asyncio.to_thread(queue.classify_uploaded, scope, candidates)
            if scope_for(state) != scope:
                raise HTTPException(409, 'The active vault changed during the scan. Scan again.')
        result = queue.remember_scan(scope, candidates, limited, uploaded)
        result['thumbnail_available'] = mediatools.tool_path('ffmpeg') is not None
        result['delete_eligible'] = any(item.get('delete_eligible') for item in candidates)
        return result

    @app.get('/api/auto-import/thumbnail')
    async def thumbnail(request: Request, scan_id: str, item_id: str):
        state, scope, queue, _inbox = context(request)
        candidate = queue.scan_candidate(scope, scan_id, item_id)
        ffmpeg = mediatools.tool_path('ffmpeg')
        if candidate is None or ffmpeg is None:
            raise HTTPException(404, 'Local preview unavailable.')
        try:
            async with preview_gate:
                if scope_for(state) != scope or queue.scan_candidate(scope, scan_id, item_id) is None:
                    raise HTTPException(404, 'Local preview expired.')
                photo = await asyncio.to_thread(autoimport.local_thumbnail, candidate, ffmpeg)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(404, 'Local preview unavailable.') from exc
        if scope_for(state) != scope or queue.scan_candidate(scope, scan_id, item_id) is None:
            raise HTTPException(404, 'Local preview expired.')
        return Response(photo, media_type='image/jpeg', headers={'Cache-Control': 'no-store'})

    @app.post('/api/auto-import/start')
    async def start(body: StartBody, request: Request):
        state, scope, queue, _inbox = context(request)
        if running(state):
            raise HTTPException(409, 'Wait for the current import batch to finish.')
        check_scope(body, scope)
        folder = clean_folder_path(body.folder, '')
        if not folder or folder != body.folder.strip():
            raise HTTPException(400, 'Enter a valid destination folder path using / between folders.')
        try:
            ids = queue.enqueue(scope, body.scan_id, [item.model_dump() for item in body.items],
                                folder, body.authorized, upload_limit, body.delete_after_upload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        start_worker(state, queue, scope, _inbox)
        return {'queued': len(ids)}

    @app.post('/api/auto-import/delete-uploaded')
    async def delete_uploaded(body: DeleteBody, request: Request):
        state, scope, queue, _inbox = context(request)
        check_scope(body, scope)
        try:
            scan = queue.consume_scan(scope, body.scan_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        ids = [item.id for item in body.items]
        if len(set(ids)) != len(ids):
            raise HTTPException(400, 'Invalid or repeated selection.')
        deleted = 0
        skipped = []
        for item_id in ids:
            candidate = scan['items'].get(item_id)
            if not candidate or not candidate.get('already_uploaded') or not candidate.get('delete_eligible'):
                skipped.append('Selected file is not a verified eligible upload.')
                continue
            job = queue.uploaded_job(scope, candidate.get('uploaded_job_id'))
            digest = candidate.get('uploaded_digest')
            message_ids = autoimport.verified_receipt_messages(job, state.catalog.get, part_size) if job else None
            if not job or not digest or message_ids is None or scope_for(state) != scope:
                skipped.append(f"{candidate.get('name', 'File')}: upload receipt is no longer current.")
                continue
            try:
                found = await state.service.verify_messages(scope[1], message_ids)
                if set(found) != set(message_ids) or scope_for(state) != scope:
                    skipped.append(f"{candidate.get('name', 'File')}: Telegram receipt could not be revalidated.")
                    continue
                delete_job = dict(job)
                delete_job.update(st_dev=candidate.get('st_dev'), st_ino=candidate.get('st_ino'), downloads_root=candidate.get('downloads_root'))
                removed = await asyncio.to_thread(autoimport.delete_verified_download, delete_job, digest, autoimport.downloads_root())
            except Exception:
                removed = False
            if removed:
                deleted += 1
            else:
                skipped.append(f"{candidate.get('name', 'File')}: local copy changed or is outside Downloads.")
        return {'deleted': deleted, 'skipped': skipped}

    @app.post('/api/auto-import/resume')
    async def resume(body: ScopeBody, request: Request):
        state, scope, queue, _inbox = context(request)
        check_scope(body, scope)
        if running(state):
            raise HTTPException(409, 'An import batch is already running.')
        queue.resume(scope)
        start_worker(state, queue, scope)
        return {'resuming': True}

    @app.post('/api/auto-import/cancel-pending')
    async def cancel_pending(body: ScopeBody, request: Request):
        _state, scope, queue, _inbox = context(request)
        check_scope(body, scope)
        queue.cancel_pending(scope)
        return {'cancelled': True}
