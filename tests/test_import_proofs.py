"""Exercise the real import worker with disposable files and a fake Telegram vault."""
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from desktop import autoimport as ai


class ImportProofTests(unittest.TestCase):
    scope = (117, 227)
    media = b'\x00\x00\x00\x18ftypisom' + b'video fixture' * 120

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inbox = ai.ManagedInbox(self.root / 'inbox', self.scope)
        self.queue = ai.ImportQueue(self.root / 'queue')
        self.service = SimpleNamespace(transfers={}, new_transfer=self.transfer,
                                       verify_documents=self.lookup)
        self.state = SimpleNamespace(service=self.service, scope=self.scope, catalog={})
        self.change = ''
        self.split = False
        self.lookups = 0

    def transfer(self, name, size):
        key = str(len(self.service.transfers) + 1)
        self.service.transfers[key] = {'name': name, 'size': size}
        return key

    async def upload(self, state, entry, gate):
        self.assertEqual(Path(entry['path']).read_bytes(), self.media)
        transfer = self.service.transfers[entry['transfer_id']]
        ids = [45, 46] if self.split else [45]
        for num, item in enumerate(ids, start=1):
            state.catalog[item] = {
                'chat_id': self.scope[1], 'folder': entry['folder'],
                'name': entry['name'] + (f'.7z.{num:03d}' if self.split else ''),
                'part_num': num if self.split else 0,
                'message_id': item + 100, 'doc_id': item + 1000,
                'size': 810 if self.split else len(self.media),
            }
        transfer.update(state='done', sent=len(self.media), item_id=45,
                        parts=len(ids), item_ids=ids)

    async def lookup(self, vault, ids):
        self.lookups += 1
        self.assertEqual(vault, self.scope[1])
        docs = [self.state.catalog[i - 100].copy() for i in ids]
        if self.change == 'replace':
            info = self.source.stat()
            self.source.rename(self.root / 'saved.mp4')
            self.source.write_bytes(self.media)
            os.utime(self.source, ns=(info.st_atime_ns, info.st_mtime_ns))
        elif self.change == 'flag':
            self.inbox.record_download(self.source, state='needs_review')
        elif self.change == 'move':
            self.state.catalog[45]['folder'] = 'Elsewhere'
        elif self.change == 'edit':
            docs[0]['doc_id'] += 100
        elif self.change == 'missing':
            docs.pop()
        elif self.change == 'lock':
            self.state.scope = None
        elif self.change == 'offline':
            raise TimeoutError('Test network interruption')
        elif self.change == 'stage':
            stage = next(self.queue.staging.rglob('*.mp4'))
            stage.rename(self.root / 'saved-stage.mp4')
            stage.write_bytes(self.media[:-1] + b'X')
        return docs

    def worker(self):
        asyncio.run(ai.run_pending(
            self.state, self.queue, self.scope, scope_for=lambda state: state.scope,
            upload_root=self.root / 'uploads', part_size=900 if self.split else 100000,
            free_name=lambda catalog, vault, folder, name, reserved: name,
            upload_runner=self.upload, upload_gate=lambda: None, managed_inbox=self.inbox))

    def send(self, name='demo.mp4'):
        self.source = self.inbox.directory / name
        self.source.write_bytes(self.media)
        self.inbox.register(self.source, name=name)
        self.assertEqual(self.queue.enqueue_browser(self.scope, self.inbox, 'Test', 100000), 1)
        self.worker()
        self.assertFalse(list((self.root / 'uploads').rglob('*.mp4')))
        return next(row for row in self.queue.list(self.scope) if row['name'] == name)

    def check_retained(self, change):
        self.change = change
        self.assertEqual(self.send()['state'], 'needs_review')
        self.assertGreater(self.lookups, 0)
        self.assertEqual(self.source.read_bytes(), self.media)
        self.assertNotEqual(self.inbox._read()[0]['state'], 'verified')

    def test_replacement_with_identical_bytes_and_timestamp(self):
        self.check_retained('replace')
        self.assertEqual((self.root / 'saved.mp4').read_bytes(), self.media)

    def test_review_flag_during_telegram_request(self):
        self.check_retained('flag')
        self.assertEqual(self.inbox._read()[0]['state'], 'needs_review')

    def test_changed_catalog_destination_during_telegram_request(self):
        self.check_retained('move')

    def test_edited_document_in_same_message(self):
        self.check_retained('edit')

    def test_missing_last_volume(self):
        self.split = True
        self.check_retained('missing')

    def test_lock_during_telegram_request(self):
        self.check_retained('lock')

    def test_offline_verification_never_replays_upload(self):
        self.check_retained('offline')
        self.queue = ai.ImportQueue(self.root / 'queue')
        self.worker()
        self.assertEqual(len(self.service.transfers), 1)
        self.assertEqual(self.source.read_bytes(), self.media)

    def recover(self):
        self.change = ''
        self.queue = ai.ImportQueue(self.root / 'queue')
        self.inbox = ai.ManagedInbox(self.root / 'inbox', self.scope)
        asyncio.run(ai.recover_scope(
            self.state, self.queue, self.scope, scope_for=lambda state: state.scope,
            part_size=100000, managed_inbox=self.inbox))
        self.assertEqual(len(self.service.transfers), 1)
        return self.queue.list(self.scope)[0]

    def test_restart_with_receipt_checks_existing_upload_only(self):
        self.check_retained('offline')
        self.queue.update(self.queue.list(self.scope)[0]['id'], state='verifying')
        self.assertEqual(self.recover()['state'], 'done')
        self.assertFalse(list(self.root.rglob('*.mp4')))
        checks = self.lookups
        self.assertEqual(self.recover()['state'], 'done')
        self.assertEqual(self.lookups, checks)

    def test_missing_source_with_wrong_cleanup_intent_keeps_only_stage(self):
        self.check_retained('offline')
        job = self.queue.job(self.scope, self.queue.list(self.scope)[0]['id'])
        self.source.unlink()
        intent = {'source': job['source'], 'browser_id': job['browser_id'],
                  'generation': job['browser_generation'] + 1, 'created': 123}
        self.queue.update(job['id'], state='verifying', cleanup_state='pending',
                          cleanup_intent=json.dumps(intent))
        self.assertEqual(self.recover()['state'], 'needs_review')
        self.assertEqual(Path(job['staged']).read_bytes(), self.media)

    def test_unreadable_receipt_does_not_authorize_cleanup(self):
        self.check_retained('offline')
        self.queue.update(self.queue.list(self.scope)[0]['id'], state='verifying',
                          proof=json.dumps([{'item_id': 'invalid'}]))
        self.assertEqual(self.recover()['state'], 'needs_review')
        self.assertEqual(self.source.read_bytes(), self.media)

    def test_altered_stage_survives_cleanup(self):
        self.change = 'stage'
        self.send()
        stage = next(self.queue.staging.rglob('*.mp4'))
        self.assertEqual(stage.read_bytes(), self.media[:-1] + b'X')

    def pause_for_upload_space(self):
        def space(path):
            free = 1 if 'uploads' in Path(path).parts else 2**30
            return SimpleNamespace(free=free, total=2**30, used=2**30 - free)
        with patch.object(ai.shutil, 'disk_usage', side_effect=space):
            self.assertEqual(self.send()['state'], 'low_disk')
        self.assertFalse(self.service.transfers)
        self.assertEqual(self.source.read_bytes(), self.media)

    def test_low_space_on_upload_volume_before_any_transfer(self):
        self.pause_for_upload_space()
        self.queue.resume(self.scope)
        self.worker()
        self.assertEqual(self.queue.list(self.scope)[0]['state'], 'done')
        self.assertEqual(len(self.service.transfers), 1)
        self.assertFalse(list(self.root.rglob('*.mp4')))

    def test_changed_source_at_same_timestamp_cannot_replace_recovery_copy(self):
        self.pause_for_upload_space()
        info = self.source.stat()
        edited = self.media[:-1] + b'X'
        self.source.write_bytes(edited)
        os.utime(self.source, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.queue.resume(self.scope)
        self.worker()
        self.assertFalse(self.service.transfers)
        self.assertEqual(self.queue.list(self.scope)[0]['state'], 'needs_review')
        self.assertEqual(self.source.read_bytes(), edited)
        self.assertEqual(next(self.queue.staging.rglob('*.mp4')).read_bytes(), self.media)

    def test_duplicate_after_prior_document_replaced(self):
        self.assertEqual(self.send()['state'], 'done')
        self.assertFalse(self.source.exists())
        self.state.catalog[45]['doc_id'] += 100
        self.assertEqual(self.send('copy.mp4')['state'], 'needs_review')
        self.assertEqual(self.source.read_bytes(), self.media)
        self.assertEqual(len(self.service.transfers), 1)

    def test_confirmed_duplicate_has_no_leftovers(self):
        self.assertEqual(self.send()['state'], 'done')
        self.assertEqual(self.send('copy.mp4')['state'], 'duplicate')
        self.assertEqual(len(self.service.transfers), 1)
        self.assertEqual(self.lookups, 2)
        self.assertFalse(list(self.root.rglob('*.mp4')))
