"""Manual browser URL boundaries and SDK checks. No external sites are visited."""
import os
import unittest
from desktop import manual_browser


class BrowserAddressTests(unittest.TestCase):
    def test_public_address(self):
        self.assertEqual(manual_browser.address_url('example.com'), 'https://example.com')
        self.assertTrue(manual_browser.public_web_url('https://media.example.org/video?id=2'))
        self.assertTrue(manual_browser.public_web_url('http://example.org:80/'))
        self.assertTrue(manual_browser.public_web_url('https://example.org:443/'))

    def test_denied_addresses(self):
        for url in ('file:///C:/secret.txt', 'javascript:alert(1)', 'https://localhost',
                    'http://127.0.0.1:12345', 'https://[::1]/', 'http://2130706433/',
                    'http://0x7f000001/', 'http://127.1/', 'http://127.0.0.1.nip.io:12345/',
                    'https://workstation.local/', 'https://example.com:1234/',
                    'https://user:pass@example.com/', 'https://example.com@localhost/',
                    'https://example.com\\@localhost/', 'http://exa mple.com/'):
            with self.subTest(url=url):
                self.assertFalse(manual_browser.public_web_url(url))
                with self.assertRaises(ValueError):
                    manual_browser.address_url(url)

    @unittest.skipUnless(os.name == 'nt', 'Windows WebView2 SDK only')
    def test_sdk_available(self):
        # Assembly check; no window or site loaded on CI.
        manual_browser.load_webview()
        from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceRequestSourceKinds
        from Microsoft.Web.WebView2.WinForms import WebView2, CoreWebView2CreationProperties
        self.assertIsNotNone(CoreWebView2WebResourceRequestSourceKinds.All)
        self.assertIsNotNone(WebView2)
        self.assertIsNotNone(CoreWebView2CreationProperties)


if __name__ == '__main__':
    unittest.main()
