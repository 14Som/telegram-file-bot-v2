"""Offline tests: synthetic file fixtures, no account or remote media."""
import asyncio
import concurrent.futures
import os
import shutil
import subprocess
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace

from desktop import autoimport as ai


class FakeService:
    def __init__(self):
        self.transfers = {}

    def new_transfer(self, name, size):
        transfer_id = f't{len(self.transfers) + 1}'
        self.transfers[transfer_id] = {'state': 'queued', 'sent': 0, 'size': size, 'name': name}
        return transfer_id


class AutoImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.inbox = self.root / 'inbox'
        self.inbox.mkdir()
        self.uploads = self.root / 'upload-cache'
        self.queue = ai.ImportQueue(self.root / 'queue')
        self.scope = (10, 20)
        self.now = time.time()
        self.video = self.inbox / 'sample.mp4'
        self.data = b'\x00\x00\x00\x18ftypisom' + b'synthetic-test-data' * 100
        self.write(self.video, self.data, 60)
        self.state = SimpleNamespace(service=FakeService(), catalog={}, scope=self.scope)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, file, data, age):
        file.write_bytes(data)
        os.utime(file, (self.now - age, self.now - age))

    def scan(self):
        return self.queue.remember_scan(self.scope, *ai.scan_folder(self.inbox, 24, now=self.now))

    def enqueue(self, *, scope=None, authorized=True, folder='Videos/Imports', title='Sample'):
        scan = self.scan()
        return self.queue.enqueue(scope or self.scope, scan['scan_id'],
                                  [{'id': scan['items'][0]['id'], 'title': title}], folder, authorized, 10**9)[0]

    def run_batch(self, runner=None, part_size=10**9):
        async def success(state, entry, _gate):
            self.assertEqual(entry['expected_import_owner'], self.scope[0])
            self.assertEqual(entry['expected_import_vault'], self.scope[1])
            self.assertEqual(Path(entry['path']).read_bytes(), self.data)
            transfer = state.service.transfers[entry['transfer_id']]
            item_id = len(state.catalog) + 1
            state.catalog[item_id] = {'chat_id': self.scope[1], 'message_id': 42, 'folder': entry['folder'], 'name': entry['name'], 'size': transfer['size']}
            transfer.update(state='done', sent=transfer['size'], item_id=item_id)
            Path(entry['path']).unlink()
        asyncio.run(ai.run_pending(self.state, self.queue, self.scope, scope_for=lambda state: state.scope,
                                   upload_root=self.uploads, part_size=part_size,
                                   free_name=lambda catalog, vault, folder, name, reserved: name,
                                   upload_runner=runner or success, upload_gate=lambda: None))

    def job(self, job_id):
        return next(job for job in self.queue.list(self.scope) if job['id'] == job_id)

    def test_scan_filters_age_partial_zero_and_new(self):
        self.write(self.inbox / 'old.mp4', self.data, 25 * 3600)
        self.write(self.inbox / 'partial.mp4.part', self.data, 60)
        self.write(self.inbox / 'zero.mp4', b'', 60)
        self.write(self.inbox / 'too-new.mp4', self.data, 1)
        self.assertEqual([x['name'] for x in self.scan()['items']], ['sample.mp4'])

    def test_scan_is_tokenized_and_source_path_not_exposed(self):
        scan = self.scan()
        self.assertNotIn('source', scan['items'][0])
        self.assertNotIn('mtime_ns', scan['items'][0])
        with self.assertRaises(ValueError):
            self.queue.enqueue(self.scope, scan['scan_id'], [{'id': 'not-a-real-id'}], 'Videos', True, 100000)

    def test_permission_and_scope(self):
        with self.assertRaises(ValueError): self.enqueue(authorized=False)
        with self.assertRaises(ValueError): self.enqueue(scope=(10, 99))

    def test_scan_application_data_is_rejected(self):
        with self.assertRaises(ValueError): ai.scan_folder(self.root / 'queue', 24, forbidden_root=self.root / 'queue')

    def test_local_thumbnail_from_generated_video(self):
        ffmpeg = os.environ.get('AUTO_IMPORT_TEST_FFMPEG') or shutil.which('ffmpeg')
        if not ffmpeg:
            self.skipTest('FFmpeg not available')
        subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                        'color=c=blue:s=320x180:d=3', '-an', '-c:v', 'mpeg4', str(self.video)], check=True, timeout=30)
        os.utime(self.video, (self.now - 60, self.now - 60))
        candidate = ai.scan_folder(self.inbox, 24, now=self.now)[0][0]
        self.assertTrue(ai.local_thumbnail(candidate, ffmpeg).startswith(b'\xff\xd8\xff'))
        self.video.write_bytes(self.data)
        with self.assertRaises(ValueError): ai.local_thumbnail(candidate, ffmpeg)

    def test_one_shot_scan_token(self):
        scan = self.scan()
        choice = [{'id': scan['items'][0]['id']}]
        self.queue.enqueue(self.scope, scan['scan_id'], choice, 'Videos', True, 100000)
        with self.assertRaises(ValueError): self.queue.enqueue(self.scope, scan['scan_id'], choice, 'Videos', True, 100000)

    def test_successful_upload_keeps_original_cleans_staging(self):
        key = self.enqueue(title='CON')
        self.run_batch()
        record = self.job(key)
        self.assertEqual(record['state'], 'done')
        self.assertEqual(record['name'], '_CON.mp4')
        self.assertEqual(record['receipt'], '[1]')
        self.assertEqual(self.video.read_bytes(), self.data)
        self.assertEqual(list(self.queue.staging.iterdir()), [])

    def test_duplicate_same_destination_only(self):
        first = self.enqueue()
        self.run_batch()
        second = self.enqueue(title='Other name')
        self.run_batch()
        self.assertEqual(self.job(second)['state'], 'duplicate')
        self.assertEqual(self.job(first)['state'], 'done')
        third = self.enqueue(folder='Another folder')
        self.run_batch()
        self.assertEqual(self.job(third)['state'], 'done')

    def test_unsafe_signature_never_reaches_runner(self):
        self.write(self.video, b'<html>not a video</html>', 60)
        job = self.enqueue()
        self.run_batch()
        self.assertEqual(self.job(job)['state'], 'failed')
        self.assertEqual(self.state.service.transfers, {})

    def test_changed_source_requires_rescan(self):
        job = self.enqueue()
        self.write(self.video, self.data + b'more', 61)
        self.run_batch()
        self.assertEqual(self.job(job)['state'], 'failed')

    def test_wrong_receipt_retains_staged_copy(self):
        job = self.enqueue()
        async def wrong(state, entry, _gate):
            item_id = 1
            state.catalog[item_id] = {'chat_id': 999, 'message_id': 42, 'folder': entry['folder'], 'name': entry['name'], 'size': len(self.data)}
            state.service.transfers[entry['transfer_id']].update(state='done', sent=len(self.data), item_id=item_id)
        self.run_batch(wrong)
        self.assertEqual(self.job(job)['state'], 'needs_review')
        self.assertTrue((self.queue.staging / job / 'Sample.mp4').is_file())
        self.assertTrue(self.video.is_file())

    def test_vault_switch_pauses_remaining(self):
        job = self.enqueue()
        self.state.scope = (10, 21)
        self.run_batch()
        self.assertEqual(self.job(job)['state'], 'paused')
        self.assertEqual(self.state.service.transfers, {})
        self.state.scope = self.scope
        self.queue.resume(self.scope)
        self.run_batch()
        self.assertEqual(self.job(job)['state'], 'done')

    def test_restart_recovers_uncertain_upload_without_retry(self):
        job = self.enqueue()
        self.queue.claim(self.scope)
        self.queue.update(job, state='uploading')
        other = self.enqueue()
        restarted = ai.ImportQueue(self.queue.directory)
        rows = {j['id']: j['state'] for j in restarted.list(self.scope)}
        self.assertEqual(rows[job], 'needs_review')
        self.assertEqual(rows[other], 'paused')

    def test_cancel_only_pending(self):
        first = self.enqueue()
        self.queue.claim(self.scope)
        second = self.enqueue()
        self.queue.cancel_pending(self.scope)
        self.assertEqual(self.job(first)['state'], 'staging')
        self.assertEqual(self.job(second)['state'], 'cancelled')

    def test_split_receipt_requires_complete_ordered_volumes(self):
        job = {'vault': 20, 'folder': 'Videos', 'name': 'Sample.mp4', 'size': 100}
        rows = {i: {'chat_id': 20, 'folder': 'Videos', 'message_id': i, 'size': 50,
                    'part_num': i, 'name': f'Sample.mp4.7z.{i:03d}'} for i in (1, 2)}
        transfer = {'state': 'done', 'sent': 100, 'parts': 2, 'item_ids': [2, 1]}
        self.assertEqual(ai.verify_receipt(transfer, rows.get, job, split=True), [2, 1])
        transfer['item_ids'] = [1]
        with self.assertRaises(ValueError): ai.verify_receipt(transfer, rows.get, job, split=True)

    def test_managed_inbox_requires_signature_and_scopes_receipt_cleanup(self):
        managed = ai.ManagedInbox(self.root / 'managed', self.scope)
        managed_video = managed.directory / 'owned.mp4'
        managed_video.write_bytes(self.data)
        record = managed.register(managed_video, name='owned')
        self.assertEqual(record['state'], 'ready')
        self.assertEqual(managed.ready()[0]['source'], str(managed_video))
        other = ai.ManagedInbox(self.root / 'managed', (10, 99))
        self.assertEqual(other.ready(), [])
        self.assertFalse(other.cleanup(managed_video))
        self.assertTrue(managed_video.is_file())
        self.assertTrue(managed.cleanup(managed_video))
        self.assertFalse(managed_video.exists())

    def test_managed_inbox_rejects_incomplete_or_tampered_download(self):
        managed = ai.ManagedInbox(self.root / 'managed', self.scope)
        partial = managed.directory / 'partial.mp4'
        managed.record_download(partial, state='downloading', received=4, total=100, name='partial')
        self.assertEqual(managed.ready(), [])
        partial.write_bytes(b'<html>not video</html>')
        managed.record_download(partial, state='ready', received=20, total=20, name='partial')
        self.assertEqual(managed.ready(), [])
        self.assertEqual(managed.activity()[0]['state'], 'needs_review')

    def test_cleanup_rejects_same_bytes_replacement_at_old_path(self):
        managed = ai.ManagedInbox(self.root / 'managed', self.scope)
        original = managed.directory / 'owned.mp4'
        original.write_bytes(self.data)
        managed.register(original, name='owned')
        moved = managed.directory / 'renamed.mp4'
        original.replace(moved)
        original.write_bytes(self.data)
        self.assertFalse(managed.cleanup(original, ai.file_digest(original)))
        self.assertTrue(original.is_file())
        self.assertTrue(moved.is_file())

    def test_manifest_review_cannot_be_forced_ready(self):
        managed = ai.ManagedInbox(self.root / 'managed', self.scope)
        original = managed.directory / 'owned.mp4'
        original.write_bytes(self.data)
        managed.register(original, name='owned')
        managed.record_download(original, state='needs_review')
        record = managed.register(original, name='owned')
        self.assertEqual(record['state'], 'needs_review')
        self.assertFalse(managed.cleanup(original, ai.file_digest(original)))
        self.assertTrue(original.is_file())

    def test_cleanup_rejects_reregistered_generation(self):
        managed = ai.ManagedInbox(self.root / 'managed', self.scope)
        original = managed.directory / 'owned.mp4'
        original.write_bytes(self.data)
        first = managed.register(original, name='owned')
        managed.register(original, name='owned')
        self.assertFalse(managed.cleanup(original, ai.file_digest(original), first))
        self.assertTrue(original.is_file())

    def test_browser_enqueue_is_unique_under_concurrency(self):
        managed = ai.ManagedInbox(self.root / 'managed', self.scope)
        for index in range(6):
            path = managed.directory / f'{index}.mp4'
            path.write_bytes(self.data)
            managed.register(path, name=path.name)
        queue = ai.ImportQueue(self.root / 'concurrent-queue')
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            counts = list(pool.map(lambda _: queue.enqueue_browser(
                self.scope, managed, 'Videos', 10**9), range(6)))
        self.assertEqual(sum(counts), 6)
        self.assertEqual(len(queue.list(self.scope)), 6)

    def test_browser_destination_is_scoped_and_attached_to_new_rows(self):
        managed = ai.ManagedInbox(self.root / 'managed', self.scope, default_folder='Videos/Old')
        managed.set_destination('Videos/New')
        path = managed.directory / 'placed.mp4'
        path.write_bytes(self.data)
        record = managed.register(path, name='placed')
        self.assertEqual(record['destination'], 'Videos/New')
        self.assertEqual(managed.destination(), 'Videos/New')


if __name__ == '__main__':
    unittest.main()
