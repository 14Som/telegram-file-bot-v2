import json
import tempfile
import unittest
from pathlib import Path

from desktop.browser_extensions import ExtensionManifestError, inspect_extension


class BrowserExtensionManifestTests(unittest.TestCase):
    def write(self, manifest):
        folder = Path(self.temp.name)
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return inspect_extension(folder)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp.cleanup()

    def base(self, **extra):
        value = {"manifest_version": 3, "name": "Local helper", "version": "1.0",
                 "action": {"default_title": "Helper"}}
        value.update(extra)
        return value

    def test_no_permission_mv3_is_displayable(self):
        info = self.write(self.base())
        self.assertEqual(info["name"], "Local helper")
        self.assertEqual(info["site_access"], ())

    def test_privileged_and_broad_access_is_rejected(self):
        for extra in ({"permissions": ["nativeMessaging"]},
                      {"permissions": ["debugger"]},
                      {"host_permissions": ["<all_urls>"]},
                      {"optional_host_permissions": ["<all_urls>"]},
                      {"optional_host_permissions": ["http://localhost/*"]},
                      {"optional_host_permissions": ["https://intranet/*"]},
                      {"optional_host_permissions": ["https://8.8.8.8/*"]},
                      {"optional_host_permissions": ["https://user:pass@example.org/*"]},
                      {"optional_host_permissions": ["https://example.org:8443/*"]},
                      {"content_scripts": [{"matches": ["http://localhost/*"], "js": ["x.js"]}]}):
            with self.subTest(extra=extra):
                with self.assertRaises(ExtensionManifestError):
                    self.write(self.base(**extra))

    def test_explicit_public_site_is_allowed(self):
        info = self.write(self.base(host_permissions=["https://example.org/*"]))
        self.assertEqual(info["site_access"], ("https://example.org/*",))
        info = self.write(self.base(permissions=["https://example.org/*"]))
        self.assertEqual(info["site_access"], ("https://example.org/*",))
        info = self.write(self.base(optional_host_permissions=["https://example.org/*"]))
        self.assertEqual(info["site_access"], ("https://example.org/*",))


if __name__ == "__main__":
    unittest.main()
