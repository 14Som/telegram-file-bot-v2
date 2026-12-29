# Auto Downloader browser upgrade plan

**Status** — Approved.

**Target** — The Windows desktop app. Build on the Auto Downloader browser and managed inbox in 2.6.51.

## What using it should feel like

Open **Auto Downloader → Open website browser**. Start from a clean new tab with an address bar, saved websites, and recent visits. Keep several sites open, save a useful page with the **★** button, and check a download without leaving the page. When an approved video finishes, it appears in **Browser inbox** for preview, rename, selection, and upload to the vault and folder you confirm.

The browser stays in its own window with a separate WebView2 profile. Tabs share website sign-in state within that browser profile. Telegram login, vault data, and the Explorer interface stay outside the website browser.

## Features in scope

| Feature | Planned experience |
| --- | --- |
| **Tabs** | A visible **+**, close buttons, clear page titles, and a loading indicator. Back, Forward, and Reload/Stop apply to the active tab. Open explicit link clicks in a new tab where appropriate. Reopen the last closed tab. Offer **Restore previous tabs** on the start page after a restart, with automatic restore off by default. |
| **Address and navigation** | One address bar with a **Go** action, clear page-load errors, and suggestions from local bookmarks and history. Support paste-and-go and copying the current address. Offer web search through a provider the user selects. Send text to that provider only when the user submits a search. |
| **Bookmarks** | A **★** button beside the address bar adds or edits the current page. A **Bookmarks** panel supports adding a website by address, editing names and addresses, searching, removing entries, and opening saved sites in a new tab. Show bookmarks on the new-tab page. |
| **History** | A searchable list grouped by date, using successful top-level page visits. Open an entry in a tab, remove individual entries, or clear history for a selected period. Store history locally in the browser profile and provide a setting to stop recording it. |
| **Downloads and progress** | A toolbar button with an active-download count opens a list showing filename, status, bytes, percentage, speed, and ETA when available. Show indeterminate progress for unknown sizes. Offer Cancel and show Pause/Resume only when WebView2 supports it for that transfer. Show errors and which videos are ready in **Browser inbox**. Keep separate statuses for the website download and the subsequent Telegram upload. |
| **Popup blocking** | Extend the browser’s existing popup handling into a built-in blocker enabled by default. Show a quiet blocked-popup count and actions to allow once or allow for a specific site. Legitimate user-selected links can open as tabs. Popups still pass the same navigation checks. |
| **Extensions** | An **Extensions** screen lists installed extensions and lets you add a compatible extension from a local unpacked folder, then enable, disable, or remove it. Show the extension name and requested site access before installation. Verify compatibility on the packaged Windows app. The built-in popup blocker works independently of extensions. |
| **Everyday controls** | Add **Find in page**, zoom controls with reset, and keyboard shortcuts for new/close/reopen tab, address focus, reload, bookmarks, history, and downloads. Keep toolbar actions labeled or discoverable by tooltip and reachable by keyboard. Keep the new-tab page and download panel usable at narrower window sizes. |

## Behavior to preserve

- Each website video download still requires explicit approval. Completed supported videos join the managed inbox under the account and vault captured at browser launch. Pending downloads keep running when you change tabs. Closing a tab or the browser must make any interruption clear.
- **Browser inbox** continues to support preview, rename, selection, and explicit vault and folder confirmation. The original local-folder scan remains available.
- Verified Telegram uploads clear only the matching app-created temporary file. Canceled, failed, or uncertain outcomes stay available for review. Local source files are preserved, and interrupted jobs never upload again automatically.
- Browser history, bookmarks, and settings stay local and outside Telegram backups. Clearing history or a finished entry from the browser’s download list must never remove a Telegram file, a user-owned file, or a managed file awaiting upload.
- Each tab, popup, redirect, and restored address goes through the existing public-address and scheme rules. Untrusted sites and extensions stay in the isolated browser profile. Request review covers extension permissions and denies access to local Explorer endpoints, native messaging, and privileged app resources. Website permission prompts and the download approval dialog remain controlled by the app.

## Decisions for this first release

- **Downloads** — Keep the managed flow for supported videos. Treat saving other file types as a separate future decision because it changes the import and cleanup workflow.
- **Extensions** — Start with the supported local-folder workflow. WebView2 loads unpacked folders through its profile API, and extension support must be enabled when the browser environment is created. Chrome or Edge store installation and toolbar action compatibility need separate validation. Start with a benign test extension and verify the installed runtime before committing to specific third-party extensions. [WebView2 extension installation](https://learn.microsoft.com/en-us/dotnet/api/microsoft.web.webview2.core.corewebview2profile.addbrowserextensionasync) · [WebView2 extension environment setting](https://learn.microsoft.com/en-us/dotnet/api/microsoft.web.webview2.core.corewebview2environmentoptions.arebrowserextensionsenabled)
- **Appearance** — Keep the Explorer’s current visual style and use a compact browser toolbar. Use a new-tab page and panels for bookmarks, history, and downloads to keep the main page area clear.

## Implementation order after approval

1. **Tabs and navigation** — Add a shared WebView2 environment with per-tab controls and a central navigation guard. Build the tab strip, address bar, new-tab page, and shortcuts. Check that closing or switching tabs disposes controls safely and preserves active downloads.
2. **Bookmarks, history, and popup controls** — Add local persistence, the bookmark star and editor, history search and clearing, closed-tab recovery, and per-site popup controls.
3. **Download center** — Reuse the existing managed inbox and download lifecycle events for the browser list and progress viewer. Make status, retry choices, and the handoff back to Explorer clear. Preserve the current vault and upload verification behavior.
4. **Extensions and final polish** — Add the extension manager to the isolated browser profile, verify supported permissions and runtime behavior, and finish keyboard navigation, layout, and recovery states.

## Release checks

- Run headless checks for navigation rules, tab switching and recovery, bookmark/history persistence and clearing, blocked popups and one-time allowances, and download state changes. Check keyboard navigation at compact and normal window sizes.
- Run native WebView2 tests on the packaged Windows build with controlled pages and a synthetic video. Confirm popup behavior, isolated extension loading and removal, download approval and cancellation, and recovery after a browser restart.
- In a dedicated test vault, verify that a completed test video appears in **Browser inbox**, uploads to the exact selected folder, and clears its temporary copy only after verification. Test that lock, vault switch, and interrupted upload retain the proper scope and avoid duplicate uploads.
- Check normal Explorer startup and existing import and update flows. After feature approval and passing verification, build the Windows installer and standalone executable, preserve the previous GitHub downloads, and back up the installed executable before replacement.
