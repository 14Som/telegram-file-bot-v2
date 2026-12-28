"""Desktop-only import queue for user-authorized, already downloaded videos.

No external site crawling, link resolution, or browser control. All network
uploads are performed by the Explorer's existing authenticated upload runner.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from pathlib import Path
import asyncio
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import time
import uuid

VIDEO_EXTENSIONS = {".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi"}
CHUNK = 4 * 1024 * 1024
MAX_SCAN = 500
MAX_BATCH = 50
MIN_AGE_SECONDS = 10
SCAN_TTL_SECONDS = 900


def safe_name(title, suffix):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title).strip(' .')[:140].rstrip(' .') or 'Video'
    if name.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}:
        name = '_' + name
    return name + suffix.lower()


def video_signature(header, suffix):
    if suffix in {'.mp4', '.m4v', '.mov'}:
        return len(header) >= 12 and header[4:8] == b'ftyp'
    if suffix in {'.mkv', '.webm'}:
        return header.startswith(b'\x1a\x45\xdf\xa3')
    if suffix == '.avi':
        return header.startswith(b'RIFF') and header[8:12] == b'AVI '
    return False


def regular_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ValueError('Only regular local files can be imported.')
    return info


def scan_folder(folder, hours, *, now=None, forbidden_root=None):
    if hours not in (24, 48, 168):
        raise ValueError('Choose a 24-hour, 48-hour or seven-day scan.')
    raw = Path(folder).expanduser()
    if not raw.is_absolute() or str(raw).startswith(('\\\\', '//')):
        raise ValueError('Enter an absolute local folder path, not a network share.')
    if os.name == 'nt':
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(raw.anchor)) not in (2, 3, 6):
            raise ValueError('Choose a local fixed, removable or RAM drive.')
    root = raw.resolve(strict=True)
    if not root.is_dir() or str(root).startswith(('\\\\', '//')):
        raise ValueError('Choose a local folder.')
    if forbidden_root is not None:
        reserved = Path(forbidden_root).resolve()
        if root == reserved or reserved in root.parents:
            raise ValueError('Choose an inbox outside the Explorer application data folder.')
    now = time.time() if now is None else now
    cutoff = now - hours * 3600
    matches = []
    for path in root.iterdir():
        if path.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        try:
            meta = regular_file(path)
        except (OSError, ValueError):
            continue
        if meta.st_size <= 0 or not cutoff <= meta.st_mtime <= now - MIN_AGE_SECONDS:
            continue
        candidate = {'id': uuid.uuid4().hex, 'source': str(path), 'name': path.name,
                     'size': meta.st_size, 'mtime_ns': meta.st_mtime_ns,
                     'modified_at': meta.st_mtime}
        matches.append(candidate)
    matches.sort(key=lambda item: (-item['mtime_ns'], item['name'].casefold()))
    return matches[:MAX_SCAN], len(matches) > MAX_SCAN


def local_thumbnail(candidate, ffmpeg):
    """Return a small, ephemeral JPEG using the already installed media helper."""
    path = Path(candidate['source'])
    before = regular_file(path)
    if (before.st_size, before.st_mtime_ns) != (candidate['size'], candidate['mtime_ns']):
        raise ValueError('Source changed since the scan.')
    suffix = path.suffix.lower()
    with path.open('rb') as stream:
        if not video_signature(stream.read(16), suffix):
            raise ValueError('Video preview unavailable.')
    demuxer = {'mp4': 'mov', 'm4v': 'mov', 'mov': 'mov', 'mkv': 'matroska', 'webm': 'matroska', 'avi': 'avi'}[suffix[1:]]
    for seek in ('2', '0'):
        command = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-nostdin',
                   '-protocol_whitelist', 'file,pipe', '-threads', '1', '-ss', seek,
                   '-f', demuxer, '-i', str(path), '-map', '0:v:0', '-frames:v', '1',
                   '-filter_threads', '1', '-vf', 'scale=320:180:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=320:180:(ow-iw)/2:(oh-ih)/2',
                   '-an', '-sn', '-dn', '-c:v', 'mjpeg', '-q:v', '5', '-f', 'image2pipe', 'pipe:1']
        result = subprocess.run(command, capture_output=True, timeout=8,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        photo = result.stdout
        if result.returncode == 0 and 4 <= len(photo) <= 2 * CHUNK and photo.startswith(b'\xff\xd8\xff'):
            after = regular_file(path)
            if (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns):
                return photo
            raise ValueError('Source changed during preview.')
    raise ValueError('Video preview unavailable.')


def stage_file(job, root):
    """Copy and hash an unchanged selected file. Never delete or edit the input."""
    source = Path(job['source'])
    before = regular_file(source)
    if (before.st_size, before.st_mtime_ns) != (job['size'], job['mtime_ns']):
        raise ValueError('Source changed since the scan. Scan again.')
    directory = root / job['id']
    directory.mkdir(parents=True, exist_ok=False)
    temporary = directory / 'import.part'
    staged = directory / job['name']
    digest = hashlib.sha256()
    count = 0
    try:
        if shutil.disk_usage(directory).free < before.st_size + CHUNK:
            raise OSError('Not enough space to stage this video.')
        with source.open('rb') as inp, temporary.open('xb') as out:
            if not video_signature(inp.read(16), source.suffix.lower()):
                raise ValueError('File signature does not match its video extension.')
            inp.seek(0)
            for block in iter(lambda: inp.read(CHUNK), b''):
                out.write(block)
                digest.update(block)
                count += len(block)
                if count > before.st_size:
                    raise ValueError('Source grew during staging.')
        after = regular_file(source)
        if count != before.st_size or (after.st_mtime_ns, after.st_size) != (before.st_mtime_ns, before.st_size):
            raise ValueError('Source changed during staging. Scan again.')
        temporary.replace(staged)
        return staged, digest.hexdigest()
    except Exception:
        temporary.unlink(missing_ok=True)
        try:
            directory.rmdir()
        except OSError:
            pass
        raise


def remove_stage(staged, root, job_id):
    """Only remove the application-created staging copy for this job."""
    safe_root = root.resolve()
    path = Path(staged).resolve()
    if path.parent != safe_root / job_id or not path.is_file():
        return
    path.unlink()
    try:
        path.parent.rmdir()
    except OSError:
        pass


def verify_receipt(transfer, get_item, job, *, split):
    """Conservatively verify the returned catalog records, not just progress."""
    if transfer.get('state') != 'done' or int(transfer.get('sent') or 0) != job['size']:
        raise ValueError('The upload did not report complete. Review in Transfers.')
    ids = list(dict.fromkeys(int(i) for i in (transfer.get('item_ids') or []))) if split else [int(transfer.get('item_id') or 0)]
    if not ids or 0 in ids or (split and len(ids) != int(transfer.get('parts') or 0)):
        raise ValueError('The uploaded media or split part set is not fully indexed.')
    parts = set()
    for item_id in ids:
        row = get_item(item_id)
        if not row or int(row.get('chat_id') or 0) != job['vault'] or not row.get('message_id') or str(row.get('folder') or '').casefold() != job['folder'].casefold():
            raise ValueError('An upload receipt does not match the intended vault and folder.')
        if not split and (int(row.get('size') or 0) != job['size'] or row.get('name') != job['name']):
            raise ValueError('The indexed name or size does not match the selected file.')
        if split:
            number = int(row.get('part_num') or 0)
            if number < 1 or int(row.get('size') or 0) < 1 or row.get('name') != f"{job['name']}.7z.{number:03d}":
                raise ValueError('A split volume does not match the expected name and part number.')
            parts.add(number)
    if split and parts != set(range(1, len(ids) + 1)):
        raise ValueError('The split part sequence is incomplete.')
    return ids


class ImportQueue:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.staging = self.directory / 'staging'
        self.staging.mkdir(exist_ok=True)
        self.db = self.directory / 'jobs.sqlite3'
        self.scan = None
        with self.connect() as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, owner INTEGER NOT NULL, vault INTEGER NOT NULL,
                folder TEXT NOT NULL, source TEXT NOT NULL, name TEXT NOT NULL,
                size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, created REAL NOT NULL,
                state TEXT NOT NULL, digest TEXT, staged TEXT, transfer_id TEXT,
                receipt TEXT, error TEXT)''')
            conn.execute('CREATE INDEX IF NOT EXISTS import_scope ON jobs(owner,vault,state,created)')
            conn.execute("UPDATE jobs SET state='paused',error='Resume after restart' WHERE state='queued'")
            conn.execute("UPDATE jobs SET state='needs_review',error='Interrupted; inspect the vault before retrying' WHERE state IN ('staging','uploading')")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db, timeout=15)) as conn:
            conn.row_factory = sqlite3.Row
            with conn:
                yield conn

    def remember_scan(self, scope, candidates, limited):
        self.scan = {'id': uuid.uuid4().hex, 'scope': scope, 'expiry': time.monotonic() + SCAN_TTL_SECONDS,
                     'items': {item['id']: item for item in candidates}, 'limited': limited}
        return {'scan_id': self.scan['id'], 'limited': limited,
                'items': [{k: v for k, v in item.items() if k not in {'source', 'mtime_ns'}} for item in candidates]}

    def scan_candidate(self, scope, scan_id, item_id):
        scan = self.scan
        if not scan or scan['id'] != scan_id or scan['scope'] != scope or scan['expiry'] < time.monotonic():
            return None
        return scan['items'].get(item_id)

    def enqueue(self, scope, scan_id, selected, folder, authorized, max_upload):
        if authorized is not True:
            raise ValueError('Confirm that you may upload the selected files.')
        scan = self.scan
        if not scan or scan['id'] != scan_id or scan['scope'] != scope or scan['expiry'] < time.monotonic():
            raise ValueError('The scan expired or the active vault changed. Scan again.')
        if not folder or not 1 <= len(selected) <= MAX_BATCH:
            raise ValueError('Choose a destination folder and 1–50 files.')
        item_ids = [entry['id'] for entry in selected]
        if len(set(item_ids)) != len(item_ids) or any(i not in scan['items'] for i in item_ids):
            raise ValueError('Invalid or repeated selection.')
        jobs = []
        for choice in selected:
            candidate = scan['items'][choice['id']]
            if candidate['size'] > max_upload:
                raise ValueError('A selected file exceeds the existing upload limit.')
            name = safe_name(choice.get('title') or Path(candidate['name']).stem, Path(candidate['name']).suffix)
            jobs.append((uuid.uuid4().hex, *scope, folder, candidate['source'], name,
                         candidate['size'], candidate['mtime_ns'], time.time(), 'queued'))
        with self.connect() as conn:
            conn.executemany('INSERT INTO jobs(id,owner,vault,folder,source,name,size,mtime_ns,created,state) VALUES(?,?,?,?,?,?,?,?,?,?)', jobs)
        self.scan = None
        return [job[0] for job in jobs]

    def list(self, scope):
        with self.connect() as conn:
            rows = conn.execute('SELECT id,name,folder,size,created,state,transfer_id,receipt,error FROM jobs WHERE owner=? AND vault=? ORDER BY created DESC LIMIT 100', scope).fetchall()
        return [dict(row) for row in rows]

    def claim(self, scope):
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("SELECT * FROM jobs WHERE owner=? AND vault=? AND state='queued' ORDER BY created LIMIT 1", scope).fetchone()
            if row is None:
                return None
            conn.execute("UPDATE jobs SET state='staging',error=NULL WHERE id=?", (row['id'],))
            return dict(row)

    def update(self, job_id, **values):
        allowed = {'state', 'digest', 'staged', 'transfer_id', 'receipt', 'error', 'name'}
        if not values or not set(values).issubset(allowed):
            raise ValueError('Invalid job update')
        with self.connect() as conn:
            conn.execute('UPDATE jobs SET ' + ','.join(f'{key}=?' for key in values) + ' WHERE id=?', (*values.values(), job_id))

    def duplicate(self, job, digest):
        with self.connect() as conn:
            row = conn.execute("SELECT id FROM jobs WHERE id<>? AND owner=? AND vault=? AND folder=? COLLATE NOCASE AND digest=? AND state IN ('done','uploading','needs_review') LIMIT 1", (job['id'], job['owner'], job['vault'], job['folder'], digest)).fetchone()
        return row is not None

    def pause_pending(self, scope, reason):
        with self.connect() as conn:
            conn.execute("UPDATE jobs SET state='paused', error=? WHERE owner=? AND vault=? AND state='queued'", (reason, *scope))

    def resume(self, scope):
        with self.connect() as conn:
            conn.execute("UPDATE jobs SET state='queued',error=NULL WHERE owner=? AND vault=? AND state='paused'", scope)

    def cancel_pending(self, scope):
        with self.connect() as conn:
            conn.execute("UPDATE jobs SET state='cancelled',error=NULL WHERE owner=? AND vault=? AND state IN ('queued','paused')", scope)


def _upload_copy(staged, target, size, split, expected_digest):
    target.parent.mkdir(parents=True, exist_ok=False)
    # The existing runner may need an additional set of split volumes.
    if shutil.disk_usage(target.parent).free < size * (2 if split else 1) + 64 * CHUNK:
        raise OSError('Insufficient free space for the upload cache and split volumes.')
    digest = hashlib.sha256()
    count = 0
    with staged.open('rb') as inp, target.open('xb') as out:
        for block in iter(lambda: inp.read(CHUNK), b''):
            out.write(block)
            digest.update(block)
            count += len(block)
            if count > size:
                raise OSError('The staged file grew during copying.')
    if count != size or digest.hexdigest() != expected_digest:
        raise OSError('The disposable upload copy does not match the staged file.')


def _cleanup_upload_copy(target, root):
    # Mirror the existing runner's cleanup without ever touching the inbox.
    if target.parent.parent.resolve().parent != root.resolve():
        return
    try:
        target.unlink(missing_ok=True)
        target.parent.rmdir()
        target.parent.parent.rmdir()
    except OSError:
        pass


async def run_pending(state, queue, scope, *, scope_for, upload_root, part_size,
                      free_name, upload_runner, upload_gate):
    """Single worker. Calls the existing runner; no second Telegram session."""
    while True:
        if scope_for(state) != scope:
            queue.pause_pending(scope, 'Unlock and return to the selected vault to resume.')
            return
        job = queue.claim(scope)
        if job is None:
            return
        job_id = job['id']
        staged = disposable = None
        transfer_id = None
        started = False
        try:
            staged, digest = await asyncio.to_thread(stage_file, job, queue.staging)
            queue.update(job_id, digest=digest, staged=str(staged))
            if queue.duplicate(job, digest):
                queue.update(job_id, state='duplicate', error='Matching bytes already imported or awaiting review in this folder.')
                try:
                    await asyncio.to_thread(remove_stage, staged, queue.staging, job_id)
                except OSError:
                    pass
                continue
            if scope_for(state) != scope:
                raise ValueError('The app was locked or vault changed while staging.')
            final_name = await asyncio.to_thread(free_name, state.catalog, scope[1], job['folder'], job['name'], set())
            job['name'] = final_name
            split = job['size'] > part_size
            disposable = upload_root / ('auto-' + job_id) / '0' / final_name
            await asyncio.to_thread(_upload_copy, staged, disposable, job['size'], split, digest)
            # No await between the final scope check and transfer registration.
            if scope_for(state) != scope:
                raise ValueError('The app was locked or vault changed before upload.')
            transfer_id = state.service.new_transfer(final_name, job['size'])
            queue.update(job_id, state='uploading', transfer_id=transfer_id, name=final_name)
            entry = {'path': str(disposable), 'name': final_name, 'folder': job['folder'],
                     'transfer_id': transfer_id, 'split': split, 'rename': split,
                     'expected_import_owner': scope[0], 'expected_import_vault': scope[1]}
            started = True
            await upload_runner(state, entry, upload_gate())
            transfer = state.service.transfers.get(transfer_id) or {}
            if transfer.get('state') == 'cancelled':
                queue.update(job_id, state='needs_review', error='Upload cancelled. Original kept; inspect any partial transfer.')
                continue
            receipt = await asyncio.to_thread(verify_receipt, transfer, state.catalog.get, job, split=split)
            queue.update(job_id, state='done', receipt=json.dumps(receipt), error=None)
            try:
                await asyncio.to_thread(remove_stage, staged, queue.staging, job_id)
            except OSError:
                pass
        except Exception as exc:
            if transfer_id and not started:
                state.service.transfers.pop(transfer_id, None)
            # An ambiguous network outcome must not cause an automatic re-upload.
            queue.update(job_id, state='needs_review' if staged is not None or started else 'failed', error=str(exc)[:500])
        finally:
            if disposable is not None:
                await asyncio.to_thread(_cleanup_upload_copy, disposable, upload_root)
