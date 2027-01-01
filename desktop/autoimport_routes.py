"""Local desktop import API. Installed only by the Windows Explorer server."""
from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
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


class RecheckBody(ScopeBody):
    job_id: str = Field(min_length=1, max_length=128)


def install(app, *, chat_id, spawn, upload_runner, upload_gate, free_name,
            upload_limit, part_size):
    app.state.auto_import_recheck_lock = asyncio.Lock()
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
                appconfig.HOME / 'auto-import' / 'browser-inbox' / f'{scope[0]}-{scope[1]}',
                scope, default_folder='Videos/Imports')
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

    def activate_scope(state, queue, scope, inbox):
        """Run durable recovery once when an unlocked scope is first seen."""
        if getattr(state, 'auto_import_scope_activation', None) == scope:
            return
        if running(state):
            return
        state.auto_import_scope_activation = scope
        recoverable = queue.recoverable(scope)
        if recoverable:
            async def recover_then_resume():
                await autoimport.recover_scope(
                    state, queue, scope, scope_for=scope_for, part_size=part_size,
                    managed_inbox=inbox)
                if scope_for(state) == scope and queue.has_queued(scope) and not running(state):
                    start_worker(state, queue, scope, inbox)
            state.auto_import_recovery = spawn(state, recover_then_resume())
        elif queue.has_queued(scope):
            start_worker(state, queue, scope, inbox)

    def resume_callback(state):
        if state.locked:
            state.auto_import_scope_activation = None
            return
        try:
            auto_root = appconfig.HOME / 'auto-import'
            if not auto_root.is_dir():
                return
            scope = scope_for(state)
            if scope is None:
                return
            queue = getattr(state, 'auto_import_queue', None) or autoimport.ImportQueue(appconfig.HOME / 'auto-import')
            state.auto_import_queue = queue
            inbox = getattr(state, 'auto_import_inbox', None)
            if inbox is None or inbox.scope != scope:
                inbox = autoimport.ManagedInbox(appconfig.HOME / 'auto-import' / 'browser-inbox' /
                                               f'{scope[0]}-{scope[1]}', scope, default_folder='Videos/Imports')
                state.auto_import_inbox = inbox
            destination = inbox.destination()
            if destination:
                queue.enqueue_browser(scope, inbox, destination, upload_limit)
                queue.resume_browser_restart_queue(scope, inbox)
            activate_scope(state, queue, scope, inbox)
        except Exception:
            state.auto_import_monitor_error = 'Auto Downloader recovery is unavailable.'

    app.state.auto_import_resume_callback = resume_callback

    preview_gate = asyncio.Semaphore(2)

    @app.get('/api/auto-import/status')
    async def status(request: Request):
        state, scope, queue, inbox = context(request)
        activate_scope(state, queue, scope, inbox)
        jobs = queue.list(scope)
        recheckable = queue.recheckable_ids(scope)
        for job in jobs:
            transfer = state.service.transfers.get(job.get('transfer_id')) or {}
            if job['state'] == 'uploading':
                job['sent'] = int(transfer.get('sent') or 0)
                job['transfer_state'] = transfer.get('state') or ''
        browser = queue.remember_browser(scope, inbox)
        for job in jobs:
            job['can_recheck'] = str(job['id']) in recheckable
        return {'owner': str(scope[0]), 'vault': str(scope[1]), 'vault_title': (state.service.status().get('vault') or {}).get('title') or 'Current vault',
                'default_folder': str(appconfig.downloads_dir()), 'running': running(state),
                 'browser_folder': inbox.destination(),
                 'monitor_active': bool(getattr(state, 'auto_import_monitor', None)
                                        and not state.auto_import_monitor.done()),
                'browser_monitor_error': getattr(state, 'auto_import_monitor_error', None),
                'inbox_scan_id': browser['scan_id'], 'inbox': browser['items'],
                'inbox_activity': inbox.activity(),
                'thumbnail_available': mediatools.tool_path('ffmpeg') is not None,
                'jobs': jobs, 'max_batch': autoimport.MAX_BATCH}

    @app.post('/api/auto-import/browser')
    async def open_browser(body: BrowserBody, request: Request):
        state, scope, queue, inbox = context(request)
        activate_scope(state, queue, scope, inbox)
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
        previous_destination = inbox.destination()
        inbox.set_destination(folder)
        try:
            state.manual_browser_process = manual_browser.launch(inbox=inbox.directory,
                                                                  owner=scope[0], vault=scope[1])
            state.manual_browser_scope = scope
            start_browser_monitor(state, queue, scope, inbox, folder)
        except OSError as exc:
            inbox.set_destination(previous_destination or '')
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
                proof = autoimport.stored_receipt_proof(job, state.catalog.get)
                if (not proof
                        or not await autoimport.verify_live_receipt(
                            state.service, scope[1], message_ids, proof, require_documents=True)
                        or not autoimport.proof_current(proof, state.catalog.get, job)
                        or scope_for(state) != scope):
                    skipped.append(f"{candidate.get('name', 'File')}: Telegram receipt could not be revalidated.")
                    continue
                delete_job = dict(job)
                delete_job.update(st_dev=candidate.get('st_dev'), st_ino=candidate.get('st_ino'), downloads_root=candidate.get('downloads_root'))
                removed = await asyncio.to_thread(
                    autoimport.delete_verified_download, delete_job, digest,
                    autoimport.downloads_root(),
                    lambda: scope_for(state) == scope and autoimport.proof_current(
                        proof, state.catalog.get, job))
            except Exception:
                removed = False
            if removed:
                deleted += 1
            else:
                skipped.append(f"{candidate.get('name', 'File')}: local copy changed or is outside Downloads.")
        return {'deleted': deleted, 'skipped': skipped}

    @app.post('/api/auto-import/recheck')
    async def recheck(body: RecheckBody, request: Request):
        state, scope, queue, inbox = context(request)
        check_scope(body, scope)
        async with state.auto_import_recheck_lock:
            if running(state) or (getattr(state, 'auto_import_recovery', None) is not None
                                  and not state.auto_import_recovery.done()):
                raise HTTPException(409, 'Wait for the current import action to finish.')
            job = queue.job(scope, body.job_id)
            if job is None:
                raise HTTPException(404, 'Import job not found in this vault.')
            allowed, reason = autoimport.recheck_policy(job)
            if not allowed or not queue.can_recheck(scope, body.job_id):
                raise HTTPException(409, reason or 'This job is not eligible for recheck.')
            result = await autoimport.recheck_job(
                state, queue, job, scope, scope_for=scope_for, part_size=part_size,
                managed_inbox=inbox if job.get('browser_id') else None)
            return result

    @app.get('/api/auto-import/storage')
    async def storage(request: Request):
        state, scope, queue, inbox = context(request)
        jobs = queue.list(scope)
        def collect():
            def safe_root(root):
                try:
                    current = root.absolute()
                    while True:
                        info = current.lstat()
                        if current.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
                            return False
                        if current.parent == current:
                            return True
                        current = current.parent
                except OSError:
                    return False

            def size(root, predicate=None):
                total = 0
                if not safe_root(root) or not root.is_dir():
                    return 0
                for path in root.rglob('*'):
                    try:
                        parent = path.parent
                        while parent != root:
                            info = parent.lstat()
                            if parent.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
                                raise OSError
                            parent = parent.parent
                        info = path.lstat()
                        if path.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
                            continue
                        if path.is_file() and (predicate is None or predicate(path)):
                            total += info.st_size
                    except OSError:
                        continue
                return total
            scoped_ids = {str(job['id']) for job in jobs}
            partial_paths = set()
            for job in getattr(getattr(state, 'downloads', None), 'jobs', {}).values():
                part = job.get('part')
                if part:
                    try:
                        path = Path(part)
                        if path.is_file():
                            partial_paths.add(path.resolve())
                    except (OSError, TypeError, ValueError):
                        pass
            partial = sum(path.stat().st_size for path in partial_paths
                          if path.is_file())
            usage = {
                'inbox': size(inbox.directory, lambda p: p.suffix.lower() in autoimport.VIDEO_EXTENSIONS),
                'stream_cache': size(appconfig.CACHE_DIR / 'stream'),
                'playback_cache': size(appconfig.CACHE_DIR / 'play'),
                'staging': size(queue.staging, lambda p: any(
                    part in scoped_ids for part in p.relative_to(queue.staging).parts[:-1])),
                'working': size(appconfig.CACHE_DIR / 'uploads', lambda p: any(
                    part.removeprefix('auto-') in scoped_ids
                    for part in p.relative_to(appconfig.CACHE_DIR / 'uploads').parts)),
                'partial': partial,
                'protected_pending': sum(
                    int(job.get('size') or 0) for job in jobs
                    if job.get('state') in {'needs_review', 'paused', 'verifying'})
            }
            return usage
        usage = await asyncio.to_thread(collect)
        # Cache bytes are informational unless the cache subsystem explicitly
        # marks them idle; never imply all stream/playback data is safe to clear.
        usage['reclaimable'] = 0
        try:
            free = shutil.disk_usage(appconfig.HOME).free
        except OSError:
            free = 0
        managed_total = sum(usage[name] for name in ('inbox', 'staging', 'working', 'partial',
                                                     'stream_cache', 'playback_cache'))
        return {'volume': str(appconfig.HOME.anchor), 'free': free, 'categories': usage,
                'total_managed': managed_total, 'protected': usage['protected_pending']}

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
