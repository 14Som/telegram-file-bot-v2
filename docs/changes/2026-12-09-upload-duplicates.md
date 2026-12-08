# Duplicate uploads ask "Replace" or "Keep both" (2.6.43 / 3.13.47)

Uploading a file whose name already exists in the target folder no longer
silently creates a second copy. Both apps now ask first, Windows-Explorer
style.

- New `POST /api/upload/check` reports, per picked path, whether the target
  folder already holds a visible item with the same name (case-insensitive,
  including the kind-default folder when uploading to the root, and the
  `<name>.7z.001` lead of a split set). Same-batch duplicates are reported
  too.
- The desktop dialog lists every conflicting file with existing size/part
  count and a per-file choice: **Keep both** (default) or **Replace**, plus
  Cancel or Upload. The mobile app shows the same choices in a bottom sheet.
- `POST /api/upload` accepts `modes` (JSON array of `"" | "keep" | "replace"`).
  Keep both picks the first free `Name (n).ext` (reserved per batch) and, for
  split uploads, renames every volume so the set still merges; Replace uploads
  the new copy first, then deletes the old catalog rows and Telegram messages,
  expanding a split set to all of its parts.
- A failed check never blocks an upload; files simply send as before.
- `Catalog.find_upload_conflicts()` adds the folder-scoped, case-insensitive
  lookup used by the check and by the upload-time decisions.
- Revision (tested in the real EXE): the conflict rows and dialogs name the
  folder the file will actually land in (for example "Documents" when
  uploading to the root), and the singular wording reads "1 file already
  exists … Choose what to do with it."

Files: `desktop/catalog.py`, `desktop/server.py`, `desktop/ui/app.js`,
`desktop/ui/styles.css`, `desktop/ui/mobile.js`, `desktop/ui/mobile.css`.
APK ships this automatically through the preBuild source/asset sync.
