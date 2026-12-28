# Auto Downloader: local video import preview

This desktop-only feature organizes videos that you have already downloaded and are entitled to store. It does not scrape websites, resolve streaming links, or run a hidden browser.

## Use the preview

1. Unlock Explorer, sign in, and select the intended vault.
2. Open **Auto Downloader** from the sidebar.
3. Enter a local inbox folder and choose a scan period (24 hours by default).
4. Scan. Review files, modification times, sizes and local thumbnails. Thumbnails require Explorer's installed optional FFmpeg helper; a play icon appears if a preview cannot be generated.
5. Select up to 50 files, optionally edit their names, choose a destination folder, and confirm permission to store them.
6. Click **Upload selected**. Explorer uses its normal transfer pipeline. Keep Explorer open while the queue runs. Use Transfers for active transfer controls.

## Reliability and limits

- Scan is non-recursive and uses local modification time, not a website publication date. The newest 500 eligible files are shown.
- A scan expires after 15 minutes. Files changed after selection must be rescanned. Source files are never deleted or renamed.
- Staging and upload copies require free local disk space. Existing Explorer upload limits and split handling apply.
- Account, vault and destination folder are pinned when a batch is selected. Pending jobs pause on a vault change or restart. Review interrupted uploads before retrying; they may already exist in the vault.
- The importer checks its own previous uploads in the same destination by SHA-256. This is not a duplicate search of your entire vault.
- Preview images are generated locally, on demand, and not saved permanently by the importer. No source URLs, provider names, or credentials are configured in the feature.
- The current preview does not include a website adapter. Future source adapters require a permitted API or feed and download rights.

## Validation

Run `python -m unittest discover -s tests -p "test_autoimport*.py" -v` with the desktop dependencies and `httpx` installed. Set `AUTO_IMPORT_TEST_FFMPEG` to a local FFmpeg executable for the real thumbnail test (or put FFmpeg on PATH).

Tests use a temporary SQLite catalog, synthetic videos, and a fake Telegram transfer service. A separate live test using a synthetic video is required before release. Do not test with private or third-party media.
