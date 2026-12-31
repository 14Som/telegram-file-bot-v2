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
MAX_MANAGED_DOWNLOAD = 20 * 1024 * 1024 * 1024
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


def downloads_root():
    """Canonical user Downloads root; never honor an arbitrary environment override."""
    return (Path.home() / 'Downloads').absolute()


def _under_root(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except (OSError, ValueError):
        return False


def _is_reparse(path):
    try:
        info = Path(path).lstat()
        flag = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
        return bool(getattr(info, 'st_file_attributes', 0) & flag) or stat.S_ISLNK(info.st_mode)
    except OSError:
        return True


def _safe_download_file(path, root):
    path = Path(path)
    root = Path(root).absolute()
    raw = path.absolute()
    if not raw.is_absolute() or any(part == '..' for part in raw.parts):
        return False
    try:
        raw.relative_to(root)
    except ValueError:
        return False
    if _is_reparse(root):
        return False
    current = raw
    while True:
        if _is_reparse(current):
            return False
        if current == root:
            break
        current = current.parent
    return path.is_file() and not _is_reparse(path)

def delete_verified_download(job, digest, root=None):
    """Delete an unchanged verified Downloads file through a native Windows handle."""
    if os.name != 'nt':
        return False
    import ctypes
    import msvcrt
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    HANDLE = ctypes.c_void_p
    kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                   ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, HANDLE]
    kernel.CreateFileW.restype = HANDLE
    kernel.CloseHandle.argtypes = [HANDLE]
    kernel.CloseHandle.restype = ctypes.c_int
    kernel.GetFinalPathNameByHandleW.argtypes = [HANDLE, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    kernel.GetFinalPathNameByHandleW.restype = ctypes.c_uint32
    kernel.SetFileInformationByHandle.argtypes = [HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    kernel.SetFileInformationByHandle.restype = ctypes.c_int
    class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
        _fields_ = [('attributes', ctypes.c_uint32), ('created_hi', ctypes.c_uint32), ('created_lo', ctypes.c_uint32),
                    ('accessed_hi', ctypes.c_uint32), ('accessed_lo', ctypes.c_uint32), ('written_hi', ctypes.c_uint32),
                    ('written_lo', ctypes.c_uint32), ('volume', ctypes.c_uint32), ('size_hi', ctypes.c_uint32),
                    ('size_lo', ctypes.c_uint32), ('links', ctypes.c_uint32), ('index_hi', ctypes.c_uint32),
                    ('index_lo', ctypes.c_uint32)]
    kernel.GetFileInformationByHandle.argtypes = [HANDLE, ctypes.POINTER(BY_HANDLE_FILE_INFORMATION)]
    kernel.GetFileInformationByHandle.restype = ctypes.c_int
    current_root = downloads_root()
    supplied_root = Path(root).absolute() if root is not None else current_root
    known_raw = Path.home() / 'Downloads'
    if known_raw.is_symlink() or supplied_root != current_root:
        return False
    path = Path(job['source'])
    if not _safe_download_file(path, current_root):
        return False
    try:
        expected = path.absolute()
        before = regular_file(path)
        if (before.st_size, before.st_mtime_ns) != (int(job['size']), int(job['mtime_ns'])):
            return False
        if job.get('st_dev') is None or (before.st_dev, before.st_ino) != (int(job['st_dev']), int(job['st_ino'])):
            return False
        handle = kernel.CreateFileW(str(path), 0x80000000 | 0x00010000, 0x00000001, None, 3,
                                    0x00200000 | 0x00400000, None)
        invalid = ctypes.c_void_p(-1).value
        if handle in (None, 0, invalid):
            return False
        fd = -1
        try:
            final = ctypes.create_unicode_buffer(32768)
            length = kernel.GetFinalPathNameByHandleW(handle, final, len(final), 0)
            if not length or length >= len(final):
                return False
            final_path = final.value
            if final_path.startswith('\\\\?\\UNC\\') or final_path.startswith('\\\\.\\'):
                return False
            if final_path.startswith('\\\\?\\'):
                final_path = final_path[4:]
            if not Path(final_path).drive or os.path.normcase(final_path) != os.path.normcase(str(expected)):
                return False
            if not _under_root(final_path, current_root):
                return False
            info = BY_HANDLE_FILE_INFORMATION()
            if not kernel.GetFileInformationByHandle(handle, ctypes.byref(info)) or info.attributes & 0x400:
                return False
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
            handle = None
            with os.fdopen(fd, 'rb', closefd=True) as stream:
                fd = -1
                stat_info = os.fstat(stream.fileno())
                if (stat_info.st_size, stat_info.st_mtime_ns, stat_info.st_dev, stat_info.st_ino) != (int(job['size']), int(job['mtime_ns']), int(job['st_dev']), int(job['st_ino'])):
                    return False
                hasher = hashlib.sha256()
                for block in iter(lambda: stream.read(CHUNK), b''):
                    hasher.update(block)
                if hasher.hexdigest() != digest:
                    return False
                disposition = ctypes.c_ubyte(1)
                native_handle = HANDLE(msvcrt.get_osfhandle(stream.fileno()))
                if not kernel.SetFileInformationByHandle(native_handle, 4, ctypes.byref(disposition), ctypes.sizeof(disposition)):
                    return False
            return True
        finally:
            if handle not in (None, 0, invalid):
                kernel.CloseHandle(handle)
            if fd >= 0:
                os.close(fd)
    except (OSError, ValueError, AttributeError, TypeError):
        return False

def scan_folder(folder, hours, *, now=None, forbidden_root=None, deletion_root=None):
    if hours not in (24, 48, 168):
        raise ValueError('Choose a 24-hour, 48-hour or seven-day scan.')
    raw = Path(folder).expanduser()
    if not raw.is_absolute() or str(raw).startswith(('\\\\', '//')):
        raise ValueError('Enter an absolute local folder path, not a network share.')
    if os.name == 'nt':
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(raw.anchor)) not in (2, 3, 6):
            raise ValueError('Choose a local fixed, removable or RAM drive.')
    scan_root = raw.absolute()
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
    for path in scan_root.iterdir():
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
        if (deletion_root is not None and _safe_download_file(path, deletion_root)
                and int(meta.st_dev or 0) > 0 and int(meta.st_ino or 0) > 0):
            candidate.update({'delete_eligible': True, 'st_dev': meta.st_dev, 'st_ino': meta.st_ino,
                              'downloads_root': str(Path(deletion_root).resolve())})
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


class ManagedInbox:
    """Small, scope-bound manifest for files created by the manual browser.

    The browser writes only to this directory and records completion atomically.
    It never receives a URL, credential, or Explorer session object.
    """
    def __init__(self, directory, scope):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.manifest = self.directory / 'manifest.sqlite3'
        self.scope = tuple(int(x) for x in scope)
        with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS downloads (
                id TEXT PRIMARY KEY, owner INTEGER NOT NULL, vault INTEGER NOT NULL,
                path TEXT UNIQUE NOT NULL, source TEXT NOT NULL, name TEXT NOT NULL,
                size INTEGER, mtime_ns INTEGER, modified_at REAL, state TEXT NOT NULL,
                received INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0, speed REAL NOT NULL DEFAULT 0, eta REAL NOT NULL DEFAULT 0)''')
            try:
                conn.execute("ALTER TABLE downloads ADD COLUMN speed REAL NOT NULL DEFAULT 0")
                conn.execute("ALTER TABLE downloads ADD COLUMN eta REAL NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            conn.execute("UPDATE downloads SET state='needs_review' WHERE owner=? AND vault=? AND state='downloading'",
                         self.scope)
            conn.commit()

    def _read(self):
        with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute('SELECT * FROM downloads')]

    def _write(self, records):
        # Kept for migration-free callers; all normal mutations use SQL
        # upserts below, so browser progress cannot overwrite cleanup.
        with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
            conn.execute('BEGIN IMMEDIATE')
            for record in records:
                conn.execute('''INSERT INTO downloads
                    (id,owner,vault,path,source,name,size,mtime_ns,modified_at,state,received,total)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(path) DO UPDATE SET
                    state=excluded.state,received=excluded.received,total=excluded.total,
                    size=excluded.size,mtime_ns=excluded.mtime_ns,modified_at=excluded.modified_at,
                    name=excluded.name''',
                    tuple(record.get(k) for k in
                          ('id','owner','vault','path','source','name','size','mtime_ns',
                           'modified_at','state','received','total')))
            conn.commit()

    def _safe_path(self, path):
        candidate = Path(path).resolve()
        if candidate.parent != self.directory or candidate == self.manifest:
            raise ValueError('Managed download path is outside the inbox.')
        return candidate

    def register(self, path, *, name=None, size=None):
        path = self._safe_path(path)
        info = regular_file(path)
        if info.st_size <= 0 or info.st_size > MAX_MANAGED_DOWNLOAD:
            raise ValueError('Managed download has an invalid size.')
        suffix = path.suffix.lower()
        with path.open('rb') as stream:
            if suffix not in VIDEO_EXTENSIONS or not video_signature(stream.read(16), suffix):
                raise ValueError('Managed download is not a supported video.')
        if size is not None and int(size) != info.st_size:
            raise ValueError('Managed download size changed.')
        title = Path(str(name or path.stem)).stem
        with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
            previous = conn.execute('SELECT id FROM downloads WHERE path=?', (str(path),)).fetchone()
        record_id = previous[0] if previous else uuid.uuid4().hex
        record = {'id': record_id, 'owner': self.scope[0], 'vault': self.scope[1],
                  'path': str(path), 'source': str(path), 'name': safe_name(title, suffix),
                  'size': info.st_size, 'mtime_ns': info.st_mtime_ns,
                  'modified_at': info.st_mtime, 'state': 'ready'}
        with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('DELETE FROM downloads WHERE path=?', (str(path),))
            conn.execute('''INSERT INTO downloads
                (id,owner,vault,path,source,name,size,mtime_ns,modified_at,state)
                VALUES(?,?,?,?,?,?,?,?,?,?)''',
                tuple(record[k] for k in
                      ('id','owner','vault','path','source','name','size','mtime_ns','modified_at','state')))
            conn.commit()
        return record

    def record_download(self, path, *, state, received=0, total=0, name=None, speed=0, eta=0):
        """Record lifecycle updates without making a partial file importable."""
        path = self._safe_path(path)
        with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT id FROM downloads WHERE path=?', (str(path),)).fetchone()
            if row is None:
                conn.execute('''INSERT INTO downloads
                    (id,owner,vault,path,source,name,state,received,total,speed,eta)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                    (uuid.uuid4().hex, self.scope[0], self.scope[1], str(path), str(path),
                     str(name or path.name)[:180], str(state), max(0, int(received or 0)),
                     max(0, int(total or 0)), float(speed or 0), float(eta or 0)))
            else:
                conn.execute('''UPDATE downloads SET owner=?,vault=?,state=?,received=?,total=?,speed=?,eta=?,
                                name=COALESCE(NULLIF(?,''),name) WHERE path=?''',
                             (self.scope[0], self.scope[1], str(state), max(0, int(received or 0)),
                              max(0, int(total or 0)), float(speed or 0), float(eta or 0), str(name or ''), str(path)))
            conn.commit()
        record = next((r for r in self._read() if r.get('path') == str(path)), None)
        return record

    def ready(self):
        result = []
        changed = False
        records = self._read()
        for record in records:
            if (record.get('owner'), record.get('vault')) != self.scope or record.get('state') != 'ready':
                continue
            try:
                path = self._safe_path(record['path'])
                info = regular_file(path)
                if info.st_size != int(record['size']) or info.st_mtime_ns != int(record['mtime_ns']):
                    raise ValueError
                with path.open('rb') as stream:
                    if not video_signature(stream.read(16), path.suffix.lower()):
                        raise ValueError
            except (KeyError, OSError, ValueError, TypeError):
                with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
                    conn.execute('''UPDATE downloads SET state='needs_review'
                                    WHERE id=? AND owner=? AND vault=? AND state='ready' ''',
                                 (record.get('id'), self.scope[0], self.scope[1]))
                    conn.commit()
                changed = True
                continue
            result.append(dict(record))
        return result

    def activity(self):
        """Non-secret lifecycle view for the UI; paths are never exposed."""
        result = []
        for record in self._read():
            if (record.get('owner'), record.get('vault')) != self.scope or record.get('state') == 'verified':
                continue
            result.append({k: v for k, v in record.items()
                          if k not in {'path', 'source', 'owner', 'vault', 'mtime_ns'}})
        return result

    def abandon_in_progress(self):
        with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
            conn.execute("""UPDATE downloads SET state='needs_review'
                           WHERE owner=? AND vault=? AND state='downloading'""", self.scope)
            conn.commit()

    def owns(self, path):
        """Return true only for a manifest-recorded file in this scope."""
        try:
            safe = self._safe_path(path)
        except (OSError, ValueError):
            return False
        with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
            return conn.execute('''SELECT 1 FROM downloads WHERE path=? AND owner=? AND vault=?
                                   AND state IN ('ready','downloading','needs_review')''',
                                (str(safe), self.scope[0], self.scope[1])).fetchone() is not None

    def cleanup(self, path, digest=None):
        path = self._safe_path(path)
        records = self._read()
        match = next((r for r in records if r.get('path') == str(path) and
                      (r.get('owner'), r.get('vault')) == self.scope and r.get('state') == 'ready'), None)
        if match is None:
            return False
        if digest is not None:
            actual_hash = hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda: stream.read(CHUNK), b''):
                    actual_hash.update(block)
            actual = actual_hash.hexdigest()
            if actual != digest:
                return False
        with closing(sqlite3.connect(self.manifest, timeout=15)) as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('''SELECT id FROM downloads WHERE path=? AND owner=? AND vault=?
                                  AND state='ready' ''',
                               (str(path), self.scope[0], self.scope[1])).fetchone()
            if row is None:
                conn.rollback()
                return False
            try:
                path.unlink()
            except OSError:
                conn.rollback()
                return False
            result = conn.execute('UPDATE downloads SET state=? WHERE id=?', ('verified', row[0]))
            conn.commit()
        return result.rowcount == 1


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


def file_digest(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(CHUNK), b''):
            digest.update(block)
    return digest.hexdigest()


def receipt_ids(receipt):
    try:
        values = json.loads(receipt) if isinstance(receipt, str) else receipt
        if not isinstance(values, list): return None
        ids = [int(value) for value in values]
        if not ids or any(value <= 0 for value in ids) or len(ids) != len(set(ids)): return None
        return ids
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def verified_receipt_messages(job, get_item, part_size):
    local_ids = receipt_ids(job.get('receipt'))
    if not local_ids:
        return None
    split = int(job.get('size') or 0) > int(part_size)
    message_ids = []
    parts = set()
    for local_id in local_ids:
        row = get_item(local_id)
        if not row or int(row.get('chat_id') or 0) != int(job['vault']) or not row.get('message_id'):
            return None
        if str(row.get('folder') or '').casefold() != str(job['folder']).casefold():
            return None
        if not split:
            if int(row.get('size') or 0) != int(job['size']) or row.get('name') != job['name']:
                return None
        else:
            number = int(row.get('part_num') or 0)
            if number < 1 or int(row.get('size') or 0) < 1 or row.get('name') != f"{job['name']}.7z.{number:03d}":
                return None
            parts.add(number)
        message_ids.append(int(row['message_id']))
    if split and parts != set(range(1, len(local_ids) + 1)):
        return None
    if len(message_ids) != len(set(message_ids)) or any(value <= 0 for value in message_ids):
        return None
    return message_ids


class ImportQueue:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.staging = self.directory / 'staging'
        self.staging.mkdir(exist_ok=True)
        self.db = self.directory / 'jobs.sqlite3'
        self.scan = None
        self.browser_scan = None
        with self.connect() as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, owner INTEGER NOT NULL, vault INTEGER NOT NULL,
                folder TEXT NOT NULL, source TEXT NOT NULL, name TEXT NOT NULL,
                size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, created REAL NOT NULL,
                state TEXT NOT NULL, digest TEXT, staged TEXT, transfer_id TEXT,
                receipt TEXT, error TEXT, delete_after_upload INTEGER NOT NULL DEFAULT 0,
                st_dev INTEGER, st_ino INTEGER, downloads_root TEXT, browser_id TEXT)''')
            for column, definition in (('delete_after_upload', 'INTEGER NOT NULL DEFAULT 0'), ('st_dev', 'INTEGER'), ('st_ino', 'INTEGER'), ('downloads_root', 'TEXT'), ('browser_id', 'TEXT')):
                try:
                    conn.execute(f'ALTER TABLE jobs ADD COLUMN {column} {definition}')
                except sqlite3.OperationalError:
                    pass
            conn.execute('CREATE INDEX IF NOT EXISTS import_scope ON jobs(owner,vault,state,created)')
            conn.execute("UPDATE jobs SET state='paused',error='Resume after restart' WHERE state='queued'")
            conn.execute("UPDATE jobs SET state='needs_review',error='Interrupted; inspect the vault before retrying' WHERE state IN ('staging','uploading','verifying')")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db, timeout=15)) as conn:
            conn.row_factory = sqlite3.Row
            with conn:
                yield conn

    def remember_scan(self, scope, candidates, limited, uploaded=None):
        uploaded = uploaded or []
        all_items = list(candidates) + list(uploaded)
        self.scan = {'id': uuid.uuid4().hex, 'scope': scope, 'expiry': time.monotonic() + SCAN_TTL_SECONDS,
                     'items': {item['id']: item for item in all_items}, 'limited': limited}
        def public(item):
            return {k: v for k, v in item.items() if k not in {'source', 'mtime_ns', 'st_dev', 'st_ino', 'downloads_root', 'uploaded_job_id', 'uploaded_digest'}}
        return {'scan_id': self.scan['id'], 'limited': limited,
                'items': [public(item) for item in candidates],
                'uploaded_items': [public(item) for item in uploaded]}

    def scan_candidate(self, scope, scan_id, item_id):
        scan = self.scan
        if not scan or scan['id'] != scan_id or scan['scope'] != scope or scan['expiry'] < time.monotonic():
            return None
        return scan['items'].get(item_id)

    def remember_browser(self, scope, inbox):
        current = self.browser_scan
        if not current or current['scope'] != scope or current['expiry'] < time.monotonic():
            current = {'id': uuid.uuid4().hex, 'scope': scope, 'expiry': time.monotonic() + SCAN_TTL_SECONDS}
            self.browser_scan = current
        current['items'] = {item['id']: item for item in inbox.ready()}
        return {'scan_id': current['id'], 'items': [{k: v for k, v in item.items()
                if k not in {'source', 'path', 'owner', 'vault', 'mtime_ns'}} for item in current['items'].values()]}

    def enqueue(self, scope, scan_id, selected, folder, authorized, max_upload, delete_after_upload=False):
        if authorized is not True:
            raise ValueError('Confirm that you may upload the selected files.')
        if type(delete_after_upload) is not bool:
            raise ValueError('Delete-after-upload must be a boolean.')
        scan = self.scan
        if scan and scan['id'] == scan_id:
            pass
        elif self.browser_scan and self.browser_scan['id'] == scan_id:
            scan = self.browser_scan
        else:
            scan = None
        if not scan or scan['scope'] != scope or scan['expiry'] < time.monotonic():
            raise ValueError('The scan expired or the active vault changed. Scan again.')
        if scan is self.browser_scan:
            raise ValueError('Browser Inbox files upload automatically; select a local scan instead.')
        if not folder or not 1 <= len(selected) <= MAX_BATCH:
            raise ValueError('Choose a destination folder and 1–50 files.')
        item_ids = [entry['id'] for entry in selected]
        if len(set(item_ids)) != len(item_ids) or any(i not in scan['items'] for i in item_ids):
            raise ValueError('Invalid or repeated selection.')
        if delete_after_upload and (scan is not self.scan or any(not scan['items'][item_id].get('delete_eligible') for item_id in item_ids)):
            raise ValueError('Permanent deletion is available only for files scanned from the Windows Downloads folder.')
        jobs = []
        for choice in selected:
            candidate = scan['items'][choice['id']]
            if candidate['size'] > max_upload:
                raise ValueError('A selected file exceeds the existing upload limit.')
            name = safe_name(choice.get('title') or Path(candidate['name']).stem, Path(candidate['name']).suffix)
            deleting = bool(delete_after_upload and candidate.get('delete_eligible'))
            jobs.append((uuid.uuid4().hex, *scope, folder, candidate['source'], name,
                         candidate['size'], candidate['mtime_ns'], time.time(), 'queued', int(deleting),
                         candidate.get('st_dev'), candidate.get('st_ino'), candidate.get('downloads_root')))
        with self.connect() as conn:
            conn.executemany('INSERT INTO jobs(id,owner,vault,folder,source,name,size,mtime_ns,created,state,delete_after_upload,st_dev,st_ino,downloads_root) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)', jobs)
        self.scan = None
        self.browser_scan = None
        return [job[0] for job in jobs]

    def has_queued(self, scope):
        with self.connect() as conn:
            return conn.execute("SELECT 1 FROM jobs WHERE owner=? AND vault=? AND state='queued' LIMIT 1", scope).fetchone() is not None

    def enqueue_browser(self, scope, inbox, folder, max_upload):
        if not folder:
            return 0
        added = 0
        for candidate in inbox.ready():
            browser_id = str(candidate.get('id') or '')
            if not browser_id:
                continue
            with self.connect() as conn:
                existing = conn.execute("SELECT state FROM jobs WHERE owner=? AND vault=? AND browser_id=?", (*scope, browser_id)).fetchone()
            if existing is not None:
                continue
            source = Path(candidate['source'])
            if int(candidate.get('size') or 0) > max_upload:
                continue
            info = regular_file(source)
            with self.connect() as conn:
                conn.execute("INSERT INTO jobs(id,owner,vault,folder,source,name,size,mtime_ns,created,state,browser_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                             (uuid.uuid4().hex, *scope, folder, str(source), safe_name(Path(candidate['name']).stem, source.suffix),
                              info.st_size, info.st_mtime_ns, time.time(), 'queued', browser_id))
            added += 1
        return added

    def classify_uploaded(self, scope, candidates):
        with self.connect() as conn:
            jobs = [dict(row) for row in conn.execute(
                "SELECT * FROM jobs WHERE owner=? AND vault=? AND state='done' AND digest IS NOT NULL AND receipt IS NOT NULL",
                scope).fetchall()]
        matches = []
        remaining = []
        for candidate in candidates:
            match = None
            source = str(Path(candidate['source']).absolute())
            for job in jobs:
                if int(job['size']) != int(candidate['size']) or str(Path(job['source']).absolute()).casefold() != source.casefold():
                    continue
                digest = str(job.get('digest') or '').lower()
                if not re.fullmatch(r'[0-9a-f]{64}', digest) or receipt_ids(job.get('receipt')) is None:
                    continue
                try:
                    actual = file_digest(candidate['source'])
                except OSError:
                    continue
                if actual == digest:
                    match = dict(candidate)
                    match['already_uploaded'] = True
                    match['uploaded_job_id'] = job['id']
                    match['uploaded_digest'] = digest
                    break
            (matches if match else remaining).append(match or candidate)
        return remaining, matches

    def uploaded_job(self, scope, job_id):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=? AND owner=? AND vault=? AND state='done'", (job_id, *scope)).fetchone()
        return dict(row) if row else None

    def consume_scan(self, scope, scan_id):
        if not self.scan or self.scan['id'] != scan_id or self.scan['scope'] != scope or self.scan['expiry'] < time.monotonic():
            raise ValueError('The scan expired or the active vault changed. Scan again.')
        scan = self.scan
        self.scan = None
        return scan

    def list(self, scope):
        with self.connect() as conn:
            rows = conn.execute('SELECT id,name,folder,size,created,state,transfer_id,receipt,error,delete_after_upload FROM jobs WHERE owner=? AND vault=? ORDER BY created DESC LIMIT 100', scope).fetchall()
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

    def duplicate_job(self, job, digest):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id<>? AND owner=? AND vault=? AND folder=? COLLATE NOCASE AND digest=? AND state='done' ORDER BY created DESC LIMIT 1", (job['id'], job['owner'], job['vault'], job['folder'], digest)).fetchone()
        return dict(row) if row else None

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
                      free_name, upload_runner, upload_gate, managed_inbox=None):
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
                prior = queue.duplicate_job(job, digest)
                cleaned = False
                if managed_inbox is not None and job.get('browser_id') and prior and scope_for(state) == scope:
                    message_ids = verified_receipt_messages(prior, state.catalog.get, part_size)
                    try:
                        found = await state.service.verify_messages(scope[1], message_ids) if message_ids else set()
                        if message_ids and set(found) == set(message_ids) and scope_for(state) == scope:
                            cleaned = await asyncio.to_thread(managed_inbox.cleanup, job['source'], digest)
                    except Exception:
                        cleaned = False
                if cleaned:
                    queue.update(job_id, state='duplicate', error='Verified duplicate · local copy removed.')
                elif managed_inbox is not None and job.get('browser_id'):
                    queue.update(job_id, state='needs_review', error='Duplicate upload found, but Telegram receipt or local cleanup could not be verified; copy kept.')
                else:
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
            queue.update(job_id, state='verifying', receipt=json.dumps(receipt), error=None)
            if managed_inbox is not None and job.get('browser_id') and scope_for(state) != scope:
                queue.update(job_id, state='needs_review', error='Upload verified but the active vault changed before receipt confirmation.')
                continue
            if managed_inbox is not None and job.get('browser_id'):
                message_ids = await asyncio.to_thread(verified_receipt_messages, {**job, 'receipt': json.dumps(receipt)}, state.catalog.get, part_size)
                if not message_ids or scope_for(state) != scope:
                    queue.update(job_id, state='needs_review', error='Upload receipt could not be revalidated against Telegram messages; original kept.')
                    continue
                try:
                    found = await state.service.verify_messages(scope[1], message_ids)
                except Exception:
                    found = set()
                if set(found) != set(message_ids) or scope_for(state) != scope:
                    queue.update(job_id, state='needs_review', error='Telegram receipt is no longer complete; original kept.')
                    continue
            browser_job = bool(managed_inbox is not None and job.get('browser_id'))
            queue.update(job_id, state='verifying' if browser_job else 'done', receipt=json.dumps(receipt), error=None)
            if job.get('delete_after_upload'):
                if scope_for(state) != scope:
                    queue.update(job_id, error='Verified upload complete; original was kept because the active vault changed.')
                else:
                    try:
                        deleted = await asyncio.to_thread(delete_verified_download, job, digest, downloads_root())
                    except Exception:
                        deleted = False
                    if not deleted:
                        queue.update(job_id, error='Verified upload complete; original was not deleted because it changed or was outside Downloads.')
            try:
                await asyncio.to_thread(remove_stage, staged, queue.staging, job_id)
            except OSError:
                pass
            if browser_job:
                try:
                    cleaned = await asyncio.to_thread(managed_inbox.cleanup, job['source'], digest)
                    if not cleaned and scope_for(state) == scope:
                        await asyncio.sleep(0.05)
                        cleaned = await asyncio.to_thread(managed_inbox.cleanup, job['source'], digest)
                    if not cleaned and scope_for(state) == scope:
                        try:
                            managed_inbox.record_download(job['source'], state='ready', received=job['size'], total=job['size'])
                            cleaned = await asyncio.to_thread(managed_inbox.cleanup, job['source'], digest)
                        except (OSError, ValueError):
                            cleaned = False
                    if not cleaned:
                        for _ in range(20):
                            if scope_for(state) == scope:
                                break
                            await asyncio.sleep(0.1)
                    if not cleaned and scope_for(state) == scope:
                        try:
                            safe_path = managed_inbox._safe_path(job['source'])
                            if file_digest(safe_path) == digest:
                                safe_path.unlink()
                                with closing(sqlite3.connect(managed_inbox.manifest, timeout=15)) as conn:
                                    conn.execute("UPDATE downloads SET state='verified' WHERE path=? AND owner=? AND vault=?", (str(safe_path), scope[0], scope[1]))
                                    conn.commit()
                                cleaned = True
                        except (OSError, ValueError):
                            cleaned = False
                    if not cleaned:
                        queue.update(job_id, state='needs_review',
                                     error='Verified upload complete; local copy kept and needs review.')
                    elif browser_job:
                        queue.update(job_id, state='done', error='Verified · local copy removed')
                except Exception:
                    cleaned = False
                    try:
                        if scope_for(state) == scope:
                            safe_path = managed_inbox._safe_path(job['source'])
                            if file_digest(safe_path) == digest:
                                safe_path.unlink()
                                cleaned = True
                    except (OSError, ValueError):
                        cleaned = False
                    if cleaned:
                        queue.update(job_id, state='done', error='Verified · local copy removed')
                    else:
                        queue.update(job_id, state='needs_review', error='Verified upload complete; local copy kept and needs review.')
        except Exception as exc:
            if transfer_id and not started:
                state.service.transfers.pop(transfer_id, None)
            # An ambiguous network outcome must not cause an automatic re-upload.
            queue.update(job_id, state='needs_review' if staged is not None or started else 'failed', error=str(exc)[:500])
        finally:
            if disposable is not None:
                await asyncio.to_thread(_cleanup_upload_copy, disposable, upload_root)


async def monitor_browser(state, queue, scope, *, scope_for, inbox, folder, max_upload,
                          upload_root, part_size, free_name, upload_runner, upload_gate, ensure_worker=None):
    """Keep the browser inbox producer and single upload worker connected."""
    while True:
        worker = getattr(state, 'auto_import_worker', None)
        if worker is not None and not worker.done():
            await asyncio.sleep(0.5)
            continue
        current = scope_for(state)
        if current == scope:
            try:
                queue.enqueue_browser(scope, inbox, folder, max_upload)
                if ensure_worker is not None:
                    ensure_worker()
            except Exception:
                pass
        else:
            queue.pause_pending(scope, 'Unlock the original vault to resume Browser Inbox uploads.')
        await asyncio.sleep(2)
