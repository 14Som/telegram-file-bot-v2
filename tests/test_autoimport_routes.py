"""FastAPI contract and real catalog integration, with a fake upload transport."""
import asyncio
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

try:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
except ImportError:
    raise unittest.SkipTest('Install desktop dependencies to run API tests')

from desktop import appconfig, autoimport_routes
from desktop.catalog import Catalog


class Service:
    def __init__(self):
        self.owner, self.vault = 11, 22
        self.transfers = {}

    def status(self):
        return {'authorized': True, 'user': {'id': self.owner}, 'vault': {'channel_id': self.vault, 'title': 'Test vault'}}

    def new_transfer(self, name, size):
        key = str(len(self.transfers) + 1)
        self.transfers[key] = {'size': size, 'name': name, 'state': 'queued'}
        return key


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.home = self.root / 'profile'
        self.inbox = self.root / 'inbox'
        self.inbox.mkdir()
        self.video = self.inbox / 'fixture.mp4'
        self.video.write_bytes(b'\x00\x00\x00\x18ftypisom' + b'fixture' * 100)
        ago = time.time() - 60
        os.utime(self.video, (ago, ago))
        self.patches = [patch.object(appconfig, 'HOME', self.home), patch.object(appconfig, 'CACHE_DIR', self.home / 'cache'), patch.object(appconfig, 'downloads_dir', return_value=self.inbox)]
        for context in self.patches: context.start()
        self.app = FastAPI()
        self.app.state.locked = False
        self.app.state.service = Service()
        self.app.state.catalog = Catalog(self.home / 'catalog.db', 22)
        async def runner(state, entry, _gate):
            transfer = state.service.transfers[entry['transfer_id']]
            item = state.catalog.upsert({'chat_id': entry['expected_import_vault'], 'message_id': int(entry['transfer_id']),
                                         'name': entry['name'], 'kind': 'video', 'size': transfer['size'], 'folder': entry['folder']})
            transfer.update(state='done', sent=transfer['size'], item_id=item)
            Path(entry['path']).unlink()
        autoimport_routes.install(self.app, chat_id=lambda state: state.service.vault,
                                  spawn=lambda state, coro: asyncio.create_task(coro),
                                  upload_runner=runner, upload_gate=lambda: None,
                                  free_name=lambda catalog, vault, folder, name, reserved: name,
                                  upload_limit=1000000, part_size=1000000)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        for context in reversed(self.patches): context.stop()
        self.temp.cleanup()

    def request_body(self, folder='Videos/Imports'):
        response = self.client.post('/api/auto-import/scan', json={'folder': str(self.inbox), 'hours': 24})
        self.assertEqual(response.status_code, 200, response.text)
        scan = response.json()
        return {'owner': '11', 'vault': '22', 'folder': folder, 'authorized': True,
                'scan_id': scan['scan_id'], 'items': [{'id': scan['items'][0]['id'], 'title': 'Fixture'}]}

    def test_scan_to_catalog_with_fake_transport(self):
        start = self.client.post('/api/auto-import/start', json=self.request_body())
        self.assertEqual(start.status_code, 200, start.text)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            payload = self.client.get('/api/auto-import/status').json()
            if not payload['running']:
                break
            time.sleep(.02)
        self.assertFalse(payload['running'])
        self.assertEqual(payload['jobs'][0]['state'], 'done', payload)
        self.assertTrue(self.video.is_file())
        self.assertIsNotNone(self.app.state.catalog.by_message(22, 1))

    def test_exact_selected_nested_folder_reaches_catalog(self):
        nested = 'Courses/2026/January'
        start = self.client.post('/api/auto-import/start', json=self.request_body(nested))
        self.assertEqual(start.status_code, 200, start.text)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            payload = self.client.get('/api/auto-import/status').json()
            if not payload['running']:
                break
            time.sleep(.02)
        self.assertEqual(payload['jobs'][0]['folder'], nested, payload)
        item = self.app.state.catalog.by_message(22, 1)
        self.assertIsNotNone(item)
        self.assertEqual(item['folder'], nested)

    def test_permission_missing_does_not_register_transfer(self):
        body = self.request_body()
        body['authorized'] = False
        result = self.client.post('/api/auto-import/start', json=body)
        self.assertEqual(result.status_code, 400)
        self.assertEqual(self.app.state.service.transfers, {})

    def test_vault_changed_since_scan(self):
        body = self.request_body()
        self.app.state.service.vault = 33
        self.assertEqual(self.client.post('/api/auto-import/start', json=body).status_code, 409)
        self.assertEqual(self.client.post('/api/auto-import/resume', json={'owner':'11','vault':'22'}).status_code, 409)
        self.assertEqual(self.app.state.service.transfers, {})

    def test_lock_is_respected(self):
        self.app.state.locked = True
        self.assertEqual(self.client.get('/api/auto-import/status').status_code, 409)

    def test_thumbnail_only_for_current_scan_and_vault(self):
        body = self.request_body()
        params = {'scan_id': body['scan_id'], 'item_id': body['items'][0]['id']}
        with patch.object(autoimport_routes.mediatools, 'tool_path', return_value='test-ffmpeg'), patch.object(autoimport_routes.autoimport, 'local_thumbnail', return_value=b'\xff\xd8\xff\xd9'):
            response = self.client.get('/api/auto-import/thumbnail', params=params)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['content-type'], 'image/jpeg')
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.app.state.service.vault = 33
            self.assertEqual(self.client.get('/api/auto-import/thumbnail', params=params).status_code, 404)

    def test_browser_launch_once_and_scope_protection(self):
        body = {'owner': '11', 'vault': '22'}
        with patch.object(autoimport_routes.manual_browser, 'launch') as launch:
            launch.return_value.poll.return_value = None
            response = self.client.post('/api/auto-import/browser', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'opened': True, 'already_open': False})
            self.assertTrue(self.client.post('/api/auto-import/browser', json=body).json()['already_open'])
            self.assertEqual(launch.call_count, 1)
            self.app.state.service.vault = 33
            self.assertEqual(self.client.post('/api/auto-import/browser', json=body).status_code, 409)
            self.app.state.locked = True
            self.assertEqual(self.client.post('/api/auto-import/browser', json=body).status_code, 409)
            self.assertEqual(launch.call_count, 1)


if __name__ == '__main__':
    unittest.main()
