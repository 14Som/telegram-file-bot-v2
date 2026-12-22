# Telegram File Explorer — UI redesign development plan

Status: Proposed, ready to start visual implementation  
Branch: `ui/apple-inspired-redesign`  
Baseline: `5a80c3327ba799ebe483fc67f60100833f2ee62d` (`main`)  
Target: Windows Explorer first, Android Explorer second

## Objective

Give the existing file library a premium, Apple-inspired visual language with calm neutral surfaces, layered translucent chrome, refined typography, consistent icons and comfortable spacing. Retain every existing feature and interaction, including platform-specific behavior. Develop an original Telegram File Explorer identity suited to Windows and Android.

## Design direction

| Element | Proposed treatment |
| --- | --- |
| Light mode | Neutral pearl-gray canvas (#F4F5F7), white content surfaces (#FFFFFF), near-black text (#202124), muted text (#626B78), deep blue primary actions (#1264D6). |
| Dark mode | Graphite canvas (#15171B), elevated charcoal surfaces (#202329), soft-white text (#F3F5F7), muted text (#A9B1BF), brighter blue actions (#6CA9FF). |
| Typography | Native system sans-serif stack, medium-weight controls, readable file names, clear 20–24 px section headings, restrained metadata. |
| Shapes | 8–12 px control corners, 14–18 px cards and sheets, rounded segmented controls, crisp inset separators. |
| Materials | Localized translucent toolbar, sidebar and sheets where supported. Solid readable fallback and restrained shadows. |
| Icons | Consistent original line glyphs from the existing icon maps, with filled or tinted active states and clear file-type distinctions. |
| Motion | Short 120–180 ms opacity/color/transform transitions for feedback, respecting reduced-motion settings. Avoid permanent blur effects over scrolling content. |

Colors are starting targets. Confirm contrast, text readability and real-device performance before finalizing tokens. Keep desktop System, Light, Dark, Mica and Acrylic, and mobile System, Light, Dark and Black theme values and persistence.

## Source map and boundaries

| Source | Responsibility |
| --- | --- |
| `desktop/ui/index.html`, `styles.css` | Windows shell, toolbar, navigation, file list/grid, inspector, dialogs, login, lock and overlay styles. |
| `desktop/ui/app.js` | Desktop icons, dynamically rendered markup, existing interactions, UI state and API calls. Edit only visual markup, classes, labels and presentation-related attributes as required. |
| `desktop/ui/mobile.html`, `mobile.css` | Android WebView screens, navigation, file surfaces, bottom sheets and touch styling. |
| `desktop/ui/mobile.js` | Mobile presentation markup and icon maps. Keep actions, state, bridge calls and request handling intact. |
| `desktop/ui/reader.js`, `viewer3d.js` | Reader and model viewer UI. Prefer stylesheet changes; any JavaScript edits must be presentation-only. |
| `android/app/src/main/res/values*/styles.xml` | Native window/status-bar theme coordination, if needed. |
| `android/app/src/main/java/com/telegramfileexplorer/mobile/PlayerActivity.java` | Native libVLC player. Limit changes to presentation and control styling if necessary, with playback and lifecycle code preserved. |

The Android Gradle build already copies `desktop/ui` into generated Android assets. Use the existing WebView architecture, vanilla HTML/CSS/JavaScript and dependencies. Preserve packaged offline assets and the existing native host.

Protected areas include `bot.py`, `database.py`, `config.py`, `desktop/server.py`, `desktop/catalog.py`, `desktop/tg.py`, `desktop/vaultstore.py`, `desktop/applock.py`, `desktop/downloadjobs.py`, `desktop/streamcache.py`, `desktop/playback.py`, `desktop/native.py`, the updater, deployment code and packaging configuration. All Python modules, API contracts, schemas, Telegram sessions, authentication, storage/backup, transfer behavior, playback engines, native bridge contracts and vendor libraries are protected throughout the redesign. Preserve existing DOM IDs, JS event bindings, data attributes, hidden/disabled states, storage keys and shortcuts unless a strictly visual change requires a coordinated presentation-only edit. No functionality is added or removed.

## Work packages

### 0. Baseline and visual reference

- [ ] Capture screenshots of the current Windows app and Android app with a synthetic or test vault, including empty, populated, loading, error, selection and disconnected states.
- [ ] Inventory controls, menus, dialogs, overlays, keyboard shortcuts and native player surfaces. Record baseline builds and existing smoke results.
- [ ] Prepare side-by-side light/dark mockups of the Windows library and Android Files view using the design direction above.
- [ ] Record current API paths, methods, payload structures and platform bridge calls for regression comparison.

### 1. Design system

- [ ] Consolidate presentation tokens in the existing desktop and mobile CSS roots: colors, typography, spacing, radii, shadow, blur, focus and motion.
- [ ] Standardize buttons, icon buttons, search fields, segmented toggles, chips, badges, lists, menus, input fields, sheets and toasts.
- [ ] Preserve disabled, busy, destructive, hover, selected and keyboard-focus treatments.
- [ ] Keep the current theme options and system-theme behavior. Ensure solid backgrounds work if backdrop filtering is unavailable.

### 2. Windows main library

- [ ] Restyle title bar and toolbar with distinct vault, server status, sync, upload and settings affordances.
- [ ] Refresh the sidebar with grouped Library, Folders, Collections, Saved views and Tags, using inset selection, consistent icons and count alignment.
- [ ] Refine breadcrumb navigation, search, filter/sort controls and the details/tiles toggle.
- [ ] Redesign the existing details table and tile grid, keeping sortable columns, thumbnail ratios, folder collages, badges, selection and infinite scrolling.
- [ ] Refine the existing preview/inspector, inline metadata, bulk action bar, and upload/download activity area. Make current progress, speed, size, state and controls easy to scan.
- [ ] Check small and wide desktop windows, long names, nested folders, selection and high-DPI monitors.

### 3. Windows secondary surfaces and media

- [ ] Apply the same system to QR/phone login, two-step password, PIN and recovery, vault selection and creation.
- [ ] Restyle all existing context menus, confirmations, folder dialogs, metadata forms, batch rename, tags, collections, saved views, settings, shortcuts and reports.
- [ ] Refresh Stars catalogue/profile cards, IMDb details and portrait/thumbnail selection.
- [ ] Refine video, image, audio, reader/PDF and 3D viewer chrome, using clear overlays and accessible controls while retaining all viewer features. Preserve seek, subtitle/audio controls, playback and reading positions.
- [ ] Cover empty, loading, error, offline, destructive-confirmation and successful-operation states consistently.

### 4. Android companion

- [ ] Carry the visual tokens into the existing five-tab navigation (Files, Folders, Favorites, Recent, More), with a refined top bar, inset tabs, file rows/cards and upload button.
- [ ] Refresh search, multi-selection, filter chips, action sheets, settings, transfers, vault selection, phone/QR login and PIN screens.
- [ ] Restyle viewer and reader chrome, and keep the native libVLC player consistent for the controls that it already exposes.
- [ ] Preserve touch targets of at least 48 dp where practical, safe-area insets, Android Back behavior, keyboard resizing, rotation, scrolling, long-press selection, player fullscreen and PiP.
- [ ] Validate mobile System, Light, Dark and Black and the native bars without requiring iOS APIs, external fonts or remote assets.

### 5. Verification and packaging

- [ ] Run JavaScript syntax checks on any changed scripts, compare DOM bindings and API/bridge contracts against baseline, and inspect the actual diff for protected paths.
- [ ] Repeat desktop and Android feature smoke tests with a disposable account/vault or fixtures. Exercise the real app where platform tools and test credentials are available.
- [ ] Build Windows with the existing `Build Explorer EXE.bat`, and verify packaging using `Build Installer.bat` in an isolated build checkout.
- [ ] Build Android using JDK 17, Android SDK 35, Python 3.13 and `android/gradlew.bat assembleDebug`. Verify install/launch on a phone or emulator.
- [ ] Capture matching after screenshots and a visual review, and compare representative scrolling, thumbnail loading and playback responsiveness with baseline.
- [ ] Open the final PR for review only when all relevant features have equivalent results and the UI is visually consistent. Update frontend cache-busting references when needed. Keep generated installers/APKs out of the UI PR unless a release is separately requested.

## Feature parity acceptance matrix

| Area | Required checks |
| --- | --- |
| Authentication and vaults | QR and phone code, 2FA, PIN setup/unlock/recovery, vault switching and creation, logout and library restore work with existing data. |
| Navigation and organization | Back/forward/up, folders, favorites, recent, continue, hidden/restore, tags, collections, saved views, filters, all sort orders and list/grid operate as before on supported platforms. |
| Selection and file actions | Mouse, keyboard, touch selection, bulk actions, file/folder operations, rename, metadata and delete confirmations retain baseline behavior. |
| Transfers and sync | Upload/download, folder uploads where supported, pause/resume/cancel, split/join, drag/drop on desktop, progress, server heartbeat and backup/restore operate through current handlers. |
| Media and metadata | Video/audio, streaming and fallback, seek/resume, subtitle/audio track operations, image viewer, reader/PDF, 3D/CAD, stars, IMDb and thumbnail selection retain existing supported operations. |
| Preferences and platform | Themes, existing saved settings, cache clear, lock, update UI, native dialogs, Android Back, fullscreen/PiP and keyboard shortcuts retain current semantics. |
| Appearance and accessibility | All screens share the visual system, focused controls are visible, no inaccessible actions or clipping, readable contrast (4.5:1 for normal text), theme coverage and motion preference. |
| Build and regression | Both platform builds pass; protected source diff is empty; relevant syntax and functional checks pass; before/after screenshots and independent test evidence are attached. |

## Delivery sequence

1. Baseline and approve the visual direction.
2. Implement design tokens and the desktop library shell as the first reviewable visual milestone.
3. Finish desktop secondary screens, dialogs and viewers.
4. Apply the design system to Android.
5. Complete independent verification and package test builds.

The initial milestone is the desktop library in light and dark modes with all its existing actions reachable. Each work package receives a separate reviewable commit. Functionality is checked after each milestone so presentation regressions are corrected before the next work package. A developer implements presentation changes on this branch and Codex independently verifies actual diffs, builds and behavior before reporting acceptance.

## Current status

The redesign branch has been created from the recorded baseline. This plan is the first commit. Implementation, screenshots, builds and live feature regression testing are pending.
