# Auto Downloader: managed browser download preview

This desktop-only feature organizes approved videos that you have downloaded manually and are entitled to store. Its separate manual website browser captures approved downloads in an application-managed temporary inbox; it does not scrape sites, resolve streaming links or automate downloads.

## Use the preview

1. Unlock Explorer, sign in, and select the intended vault.
2. Open **Auto Downloader** from the sidebar.
3. Click **Open website browser** to open an Explorer-owned WebView2 window with an address bar, Back, Forward and Reload. Enter a public website address yourself. Use the site's normal controls and approve only videos you have permission to download. Completed approved downloads appear automatically in **Browser inbox**.
4. Review browser-inbox files, sizes and optional local thumbnails. The inbox is temporary and scoped to the account and vault selected when the browser opened.
5. Optionally use the existing **Local folder scan** workflow instead. It remains available for already-downloaded user files and does not scan the managed browser inbox.
6. Select up to 50 files, optionally edit their names, choose a destination folder, and confirm permission to store them.
7. Click **Upload selected**. Explorer uses its normal authenticated transfer pipeline. Keep Explorer open while the queue runs. Use Transfers for active transfer controls.

## Reliability and limits

- Scan is non-recursive and uses local modification time, not a website publication date. The newest 500 eligible files are shown.
- A scan expires after 15 minutes. Files changed after selection must be rescanned. User-owned local source files are never deleted or renamed; managed browser files are deleted only after a verified receipt matches the destination.
- Staging and upload copies require free local disk space. Existing Explorer upload limits and split handling apply.
- Account, vault and destination folder are pinned when a batch is selected. Pending jobs pause on a vault change or restart. Review interrupted uploads before retrying; they may already exist in the vault.
- The importer checks its own previous uploads in the same destination by SHA-256. This is not a duplicate search of your entire vault.
- Preview images are generated locally, on demand, and not saved permanently by the importer. No source URLs, provider names, or credentials are configured in the feature.
- The browser does not accept local file URLs, literal IP addresses, local hostnames or nonstandard ports. It has its own local browser profile, no Telegram bridge, and no website names or URLs in repository configuration. User-initiated popup links are opened in the browser; unrequested popups are blocked.
- The browser remains separate from the authenticated Explorer interface. Closing the browser during active downloads marks them for review. Browser history and cookies can remain on this PC in its separate profile; no website is selected or accessed by this feature until you type an address.
- The current preview does not include an automated website adapter.

## Validation

Run `python -m unittest discover -s tests -p "test_autoimport*.py" -v` with the desktop dependencies and `httpx` installed. Set `AUTO_IMPORT_TEST_FFMPEG` to a local FFmpeg executable for the real thumbnail test (or put FFmpeg on PATH).

Tests use a temporary SQLite catalog, synthetic videos, and a fake Telegram transfer service. A separate live test using a synthetic video is required before release. Do not test with private or third-party media.
