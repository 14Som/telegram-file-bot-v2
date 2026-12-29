"""Offline tests for isolated browser local state."""
import json
from pathlib import Path
import tempfile
import unittest
from desktop.browser_store import BrowserStore
from desktop.manual_browser import BrowserTabManager

class BrowserStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = BrowserStore(Path(self.temp.name) / "profile")
    def tearDown(self): self.temp.cleanup()
    def test_bookmark_history_suggestions_and_recording_toggle(self):
        self.store.save_bookmark("https://example.test/video", "Owned video")
        self.store.record_visit("https://example.test/video", "Owned video")
        self.assertEqual(self.store.suggestions("owned")[0]["url"], "https://example.test/video")
        self.store.set_recording(False)
        self.store.record_visit("https://example.test/hidden", "Hidden")
        self.assertEqual(len(self.store.history()), 1)
        self.store.delete_history(self.store.history()[0]["id"])
        self.assertEqual(self.store.history(), [])
    def test_popup_policy_extensions_and_tab_recovery(self):
        self.assertFalse(self.store.popup_allowed("example.test"))
        self.store.allow_popup("example.test")
        self.assertTrue(self.store.popup_allowed("example.test"))
        folder = Path(self.temp.name) / "extension"; folder.mkdir()
        (folder / "manifest.json").write_text(json.dumps({"name":"Safe fixture","version":"1","permissions":["storage"],"host_permissions":["https://example.test/*"]}))
        extension = self.store.install_extension(folder)
        self.assertEqual(extension["permissions"], ["storage", "https://example.test/*"])
        manager = BrowserTabManager(); first = manager.new("https://example.test", "Example")
        manager.close(first["id"]); self.assertEqual(manager.reopen()["url"], "https://example.test")

if __name__ == "__main__": unittest.main()
