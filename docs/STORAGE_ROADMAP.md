# Telegram File Explorer | Desktop engineering roadmap

**Decision proposed** — Start with a narrow Windows patch that proves the right Telegram copy exists and removes only the exact local file that was uploaded. Then make transfers recoverable and visible, give users control over local disk space, and build faster browsing and richer media tools on that foundation.

**Planning baseline** — Windows 2.6.59, commit `c695ba4` on `feature/auto-downloader`. This is a proposal. Release numbers and delivery dates beyond this baseline are unassigned.

## 1. What should get better

| Everyday question | Experience we want |
| --- | --- |
| Did my video actually upload? | One row shows the vault, folder, Telegram verification, local cleanup and a link to the uploaded file. |
| Why is a video still on my PC? | The app identifies which copy remains, how many bytes it uses, why it is protected and the safe next action. |
| What if my PC restarts? | The app picks up from the last proven step. An uncertain upload cannot silently send a second copy. |
| Can I organize a big library quickly? | Jump to any folder using the keyboard, preview conflicts between panes and return to the same place after viewing a file. |
| Where did I see that line? | Search indexed subtitles alongside document text and OCR, then open the matching moment or page. |
| Could I get my library back? | Check the last snapshot, rehearse recovery separately and see which media is reachable before applying anything. |

## 2. Evidence behind the order

The offline suite passed **34 of 34 tests** using `python -m unittest discover -s tests -q` with a temporary app home and the local FFmpeg fixture. A separate one-off probe exercised the real `ManagedInbox`, `ImportQueue` and `run_pending` with disposable files, a simulated upload and a simulated Telegram response. These checks did not contact Telegram, inspect a personal vault or exercise the installed app.

| Priority | Probe at the point of remote verification | Observed on 2.6.59 | Required behavior |
| --- | --- | --- | --- |
| Control | Return the expected message ID | Job done, inbox and stage empty | Keep automatic cleanup for a fully proven match. |
| P0 | Rename the source away and write identical bytes to the old path | The replacement was deleted. The renamed original survived. | Reject the new file identity even when content matches. Retain it and show review. |
| P0 | Mark the manifest entry `needs_review` before returning the expected ID | Job done, entry marked verified, file deleted | Treat a changed entry as a stop. Never force it back to ready. |
| P1 | Return no matching message | Job in review, original and one staged video retained | Preserve recoverability, explain the extra copy and safely reclaim redundant staging when provable. |

**Code review findings to test next**

- [Inbox registration and cleanup](../desktop/autoimport.py#L363) and [cleanup retries](../desktop/autoimport.py#L905) rely on paths and content. A fallback rewrites the manifest and two paths can unlink a file directly. [Windows Downloads](../desktop/autoimport.py#L98) already has a stronger handle-based identity check worth sharing.
- [Receipt validation](../desktop/autoimport.py#L501) checks local transfer and catalog metadata. [Telegram verification](../desktop/tg.py#L1925) currently answers which message IDs exist. That alone cannot distinguish media replaced inside a message. New opt-in Windows imports also need a live check before deletion. This is a review finding, separate from the simulated failures.
- [Queue initialization](../desktop/autoimport.py#L573) conservatively pauses or flags interrupted work. [Browser monitoring](../desktop/autoimport_routes.py#L86) depends on launching the browser, and [monitor errors](../desktop/autoimport.py#L963) can be silent. Save the intended destination and resume only known-safe steps.
- [Import results](../desktop/autoimport.py#L938) can put success text in an error field. The [import view](../desktop/ui/autoimport.js#L321) and [Transfer Center](../desktop/ui/app.js#L9542) need one explicit interpretation of each state. The [existing workflow](../.github/workflows/auto-import-preview.yml) runs a subset of tests for a different preview branch or on manual dispatch.

## 3. Delivery map

Each row is a separately reviewable work package. Sizes are rough engineering effort for one developer including tests, excluding release review, network waits and large-library soak time. Re-estimate after 00. Later packages can ship in smaller pieces.

| ID | Package | Depends on | Effort | Exit condition |
| --- | --- | --- | --- | --- |
| 00 | Regression baseline and fixtures | Current checkout | 1–2 days | Repeatable Windows run, two reproduced failures, working upgrade and rollback fixtures |
| 01 | Verified upload and safe cleanup | 00 | 3–5 days | All four cleanup paths reject invalid proof and preserve changed files |
| 02 | Restart recovery and PC storage | 01 | 5–8 days | No blind resend, wrong folder or unexplained retained files in fault tests |
| 03 | Transfer Center and desktop polish | 02 state contract | 3–5 days | One row per download, clear action and accessible controls |
| 04 | Explorer, filing and search | 03 shared controls | 5–8 days | Keyboard, two-pane preview and search pass large-library checks |
| 05 | Media and content discovery | 04 search interface | 4–7 days | Search opens the right scene and playback stays responsive under load |
| 06 | Recovery Center and two-PC safety | 00 restore fixtures, 02 job recovery | 4–7 days | Isolated restore and two-device conflict drill pass |
| 07 | Android follow-through | Stable shared contracts from shipped packages | Scope after device tests | No regressions in mobile sync, playback, transfers or lock behavior |

```mermaid
flowchart LR
    A["00 · Baseline"] --> B["01 · Safe cleanup"]
    B --> C["02 · Recovery + disk"]
    C --> D["03 · Transfer Center"]
    D --> E["04 · Explorer + search"]
    E --> F["05 · Media"]
    C --> G["06 · Restore drills"]
    F --> H["07 · Android polish"]
    G --> H
```

Ship 01 as a small safety patch once its own gates pass. Prototype the read-only screens using fixtures while 02 is under way. Package 06 can move ahead of media if restore tests expose risk. Compatibility checks for shared Android code run from the first change.

## 4. Non-negotiable compatibility

- **Ownership** — Keep account, vault, folder and lock boundaries. The browser automatically processes eligible completed videos in its own managed inbox. Preserve manual Windows Downloads selection, explicit deletion consent and the separate action for earlier imports. No whole-PC watcher, automatic deletion of user downloads, or cleanup by file extension.
- **Data** — Preserve existing catalogs, folder IDs or paths, receipts, metadata, thumbnails, tags, watch positions, bookmarks, PIN recovery, settings and snapshots. A snapshot restores library information. It cannot recreate deleted Telegram media.
- **Transfers** — Keep split and rejoin, cancellation, resume, active downloads and current same-vault semantics. Preserve the [cross-vault move](../desktop/server.py#L4327) destination byte comparison and source recheck. Never substitute a weaker verification tier.
- **Limits** — Preserve the 20 GiB managed-video ceiling, 500 scan results, 50 selections per import and 10-second scan age floor. Retain 2,000 MiB split volumes, 64 GiB desktop split cap, 300-item bulk limit and 50-vault limit. Test the relevant boundaries on each touched path. See [import](../desktop/autoimport.py#L24), [volumes](../desktop/tg.py#L133), [split cap](../desktop/server.py#L134), [bulk](../desktop/server.py#L4005) and [vaults](../desktop/appconfig.py#L49).
- **Architecture** — Work inside the existing desktop client, SQLite databases and local UI. No bot deployment, compulsory service, UI framework rewrite, new telemetry or storage format conversion. Preserve all current browser controls, readers, players and optional tool fallbacks.
- **Platforms** — [Android pre-build](../android/app/build.gradle#L106) imports desktop code and UI. Check every shared change on mobile. Keep desktop-only features unavailable there and honor upload-disabled mode.

## 5. First implementation brief | 00 and 01

**Goal** — Make an automatic browser upload end in a verified library item with its local working files removed, or a protected local copy with a precise reason. Deletion is irreversible. An unproven result always retains the source.

### 00 · Reproducible baseline

1. Branch from the reviewed commit after checking the current diff. Use an isolated app home and synthetic vaults A and B. Create small generated videos, split fixtures with a reduced test threshold and a sanitized 2.6.59 queue, manifest and catalog. Include both successful and interrupted legacy jobs.
2. Reproduce the table in section 2 in `tests/test_autoimport_browser_cleanup.py`. Use a real temporary queue and inbox, a stub transfer that writes a matching catalog row and a controllable remote lookup. Inject each change during the awaited lookup. Record the job, manifest and remaining files. Keep red evidence with the review, then ship tests with the fix.
3. Extend [Windows checks](../.github/workflows/auto-import-preview.yml) to run full discovery on release branches and pull requests. Keep manual previews. Add real Windows handle tests, JavaScript syntax checks and a packaged headless smoke run. Flag missing FFmpeg or skipped required cases explicitly. Keep credentials and user paths out of logs.
4. Measure cold start, folder opening, search, upload throughput, peak temporary disk use and playback seek latency on fixed fixtures. Record hardware, app version and sample count. No performance numbers in this plan are measured baselines.

### 01 · Small, ordered changes

| Slice | Implementation boundary | Acceptance |
| --- | --- | --- |
| 01A · Pin the source | `desktop/autoimport.py`, `desktop/manual_browser.py` | Record a non-reused download generation, owner, vault, expected manifest state, volume/file identity, size and high-resolution modification time when complete. Revalidate while staging. |
| 01B · Prove the upload | `desktop/tg.py`, `desktop/autoimport.py`, upload result in `desktop/server.py` | Persist expected catalog IDs, message IDs, document IDs, sizes and part count from the completed upload before awaiting live verification. Fetch current document metadata in batches for the intended vault. Keep existing message-only callers compatible. |
| 01C · Guard deletion | `desktop/autoimport.py`, `desktop/autoimport_routes.py` | Share one guarded file operation with separate managed-inbox and Windows Downloads eligibility rules. Apply it to new browser uploads, browser duplicates, selected Windows uploads and previously imported Windows files. Remove direct unlink fallbacks and forced ready transitions. |
| 01D · Report outcome | `desktop/ui/autoimport.js`, queue response, importer tests | Distinguish uploaded, verified, removed, retained by choice and review. Keep existing API fields compatible. A successful cleanup has no error styling. |

**Proof before cleanup**

1. Validate the completed transfer, byte count, current owner, vault, folder, catalog entry and expected name. For a previous upload require a trusted matching content digest and a fresh check of its receipt. A name or same-size match never qualifies.
2. Require the complete live set of expected message and document identities and sizes. Validate every split volume against its own saved identity, index and size. Reject gaps, duplicates, wrong media and unexpected parts. Do not compare an archive's total bytes directly with raw video size.
3. Recheck scope and authorization after every wait and at the final removal boundary. Claim the same eligible manifest generation with a conditional update. Under the same protected operation, reject changed identity, links, reparse points, multiple hard links, changed bytes and out-of-root paths. Hash and delete through the validated Windows handle. If safe identity cannot be established, keep the file.
4. Save cleanup intent before removal and reconcile the file and manifest afterwards. A crash between database and filesystem operations needs explicit recovery. A missing source without a matching intent is an unknown outcome. Preserve any recoverable stage until its safety is proven.
5. Log a reason code and a user-readable result. Never silently re-upload an uncertain job. An older receipt without enough evidence permits viewing and review only. Keep existing readback verification for cross-vault moves. Optional full readback for imports is a later, bandwidth-intensive choice.

**What “verified” means** — The default proposal confirms that the expected Telegram documents exist, match the upload records and have the expected sizes. It does not independently compare every remote byte or guarantee future availability. Offer a separate “Compare every byte” option only after testing streamed readback and split reconstruction without unnecessary persistent copies.

### Release-blocking tests for 01

| Fault or scenario | Must observe |
| --- | --- |
| Normal download, same-folder duplicate, different destination | One intended library result per destination. A proven duplicate needs no second upload. Inbox, stage and temporary upload copy are empty on success. |
| Replacement with same bytes or same size and timestamp, changed parent, locked file, hard link or junction | Replacement and unrelated files survive. No forced manifest reset. |
| Owner, vault, lock, folder or manifest change during verification or cleanup | Stop, keep the local copy and show why. Test the change immediately before the destructive operation too. |
| Empty lookup, timeout, document edited under same message ID, missing final split part or repeated ID | No deletion. Retry only the check when sufficient proof exists. |
| Windows deletion off, on, revoked or stale scan token | Only an explicitly eligible, unchanged selected file with fresh remote proof can be removed. |
| Crash after sending, recording receipt, saving cleanup intent or deleting | No speculative resend or deletion of a new file at the old path. At minimum flag ambiguous cases for review in 01. Automate proven recovery in 02. |
| Legacy queue upgrade and older executable rollback | Original records stay readable. Ambiguous and in-flight work stays paused across rollback. No obsolete worker may consume protected work. |

## 6. What comes after the safety patch

### 02 · Restart recovery and PC storage

**02A · Resume the right work.** Bind owner, vault, selected folder and download ID when each browser download starts. Changing the destination affects future downloads only. Preserve explicit folder precedence over filing rules. Reconcile paused work on unlock of the correct vault, even if the browser is closed. If a folder disappeared, request a destination before continuing. Never redirect silently to the root.

- Enforce one logical job per owner, vault and managed download generation. Check legacy duplicates before creating a scoped uniqueness constraint. Use transactional worker claims. A content hash alone cannot distinguish two intentional destinations.
- Keep separate facts for transfer, remote verification and cleanup. Persist attempts, retry time, reason, receipt and cleanup intent. Reuse the current state field for older clients. Avoid a second independent transfer queue.
- Allow bounded retries with backoff for safe reads and transient locks. Respect Telegram wait responses, offline status, logout, pause and cancellation. Replace silent monitor failures with a visible health state and redacted local diagnostics.

| Last durable fact | Safe action on restart |
| --- | --- |
| Explicit pause or wrong vault | Wait for the user or matching unlocked vault. |
| Ready file and upload has never started | Validate identity and destination, then resume automatic processing if still authorized. |
| Send started without conclusive receipt | Try a read-only reconciliation. Escalate uncertainty without sending again. |
| Receipt stored, verification incomplete | Check the recorded remote objects. |
| Verified, cleanup pending | Revalidate live proof, policy and local identity before cleanup. |
| Cleanup intent saved, source gone | Check the recorded generation and remaining working files. Reconcile the result without touching a replacement. |

**02B · Show “On this PC” beside the existing library storage report.** Start with a read-only breakdown by disk. Separate managed inbox, pending recovery files, upload work, partial downloads, playback cache, stream cache, thumbnails and protected personal files. Distinguish actual usage, configured limits and reclaimable bytes. Count physical files once. Never enumerate unrelated folders.

- Estimate free space per volume before staging, uploading and splitting. On the current path a video can temporarily coexist as source, stage and upload copy before split overhead. Reserve for active jobs and recheck growing downloads. Explain the shortfall and offer pause or cache cleanup.
- Offer **Clear idle cache** with a preview and **Minimize video storage** for smaller, shorter-lived playback caches. Keep active streams, recovery files, user downloads, custom covers, portraits and index data protected. Report exactly what was cleared.
- Drop a redundant managed stage only after confirming another recoverable identical copy and the job's recovery requirements. If a file is locked, show pending cleanup. Never promise zero local bytes while streaming, offline or awaiting verification.
- Measure a single-stage upload prototype separately. The uploader must never rename or consume the only recoverable source. Keep the current path until cancellation, split, disk-full and crash tests pass.

**Code anchors** — [queue and staging](../desktop/autoimport.py#L573), [browser lifecycle](../desktop/manual_browser.py#L1036), [cache protection](../desktop/server.py#L1277), [streaming](../desktop/streamcache.py#L28) and [playback](../desktop/playback.py#L39).

### 03 · One Transfer Center and a calmer desktop

Proposed layout with illustrative names and sizes

```text
Auto Downloader                                          Transfers  2
[ Browser · Automatic ]   [ Windows Downloads · Choose files ]

Save to    Main Storage 1  /  TV Shows  /  Season 2       [ Change ]
[ Open website browser ]                 Auto-upload on · Monitor ready

Today                                         All   Active   Needs review
Episode 03.mp4      Telegram verified      Local copy removed     Open file
Episode 04.mp4      Waiting for network    620 MB kept safely     Check again

On this PC          620 MB pending         180 MB idle cache      Review space
```

- Put destination and automatic behavior above the browser button. Keep Chrome-style tabs, close buttons, bookmarks, history, extensions, popup controls and download progress. The Windows tab owns selection, scan scope, already-uploaded results and explicit removal choices.
- Join browser download, import and underlying transfer by stable IDs. Show one row per logical operation from download through cleanup, including speed, bytes, destination and timestamps. Preserve existing ordinary upload and download actions. Use an explicit unknown state that cannot be mistaken for success.
- Show one appropriate primary action per state. **Check again** validates the existing receipt. **Retry cleanup** rechecks the proof and retries removal. **Open file** reveals the Telegram item. **Review** explains uncertainty. **Retry upload** is available only when it is safe to send again.
- Give the toolbar a compact progress ring, an expandable details drawer and a quiet success transition. Use translucent surfaces on controls with readable solid fallbacks, high-contrast focus rings, text plus icons, keyboard operation and reduced motion. Keep content still while reading or watching. Test dark, light and system themes, narrow windows, 100–200% scaling and zero-size resize events.
- Use shared status rendering across [Auto Downloader](../desktop/ui/autoimport.js#L62), [Transfer Center](../desktop/ui/app.js#L9542) and browser history. Scrub paths and reset visible state on lock or vault change. Test at least 150 jobs so pagination cannot silently hide older failures.

### 04 · Explorer and search

| Order | User improvement | How to prove it |
| --- | --- | --- |
| 04A | Quick switcher for actions, pinned folders and recent destinations per vault. Remember view, scroll, selection and active pane when returning from previews. | Check shortcut conflicts, keyboard-only use, two windows and vault isolation. Clear stale selection when items change. |
| 04B | Keep folder tiles in both panes. Add a preview of names, bytes, collisions, skipped items and available undo before copy or move. Offer skip or keep both. | Run same-folder, nested-folder, conflicting-name, cancellation and stale-source fixtures. Cross-vault moves retain full destination readback. |
| 04C | Extend the single-filename filing preview to a whole selection. Explain which rule wins, preview the destination and group eligible changes in Activity. | Preview has no writes. Recheck the rule revision before applying. Show exactly which actions can be undone. |
| 04D | Combine file, OCR, document and indexed subtitle results with source badges, highlighted matches, index coverage, skip reasons and retry for failed items only. | Match known fixtures, protect hidden items and avoid stale snippets after edit, removal or vault switch. Go to a page or cue only when a locator exists. |
| 04E | Add a side-by-side duplicate review with keep recommendations, affected folders, annotations and estimated savings. Separate exact matches from visual similarity. | Similarity never triggers automatic removal. Hiding a library entry is never counted as recovered PC or Telegram storage. |

**Engineering focus** — Reuse [catalog fingerprints](../desktop/catalog.py#L1871), [undo preconditions](../desktop/catalog.py#L2420), [filing logic](../desktop/librarytools.py) and [bounded indexing](../desktop/server.py#L3428). For Downloads scans, query by scope and candidate size first, hash each unchanged candidate once per scan and revalidate before any cleanup. Keep results paged and cancel stale queries.

### 05 · Media and content discovery

1. **Find a scene** — Index available subtitle text on an opt-in, per-vault basis. Retain track, language, cue time and media identity. Open from a result at the correct timestamp, apply subtitle delay once and keep pause-after-jump working. Start with sidecar files. Add embedded tracks only where extraction is bounded. No whole-library video downloads.
2. **Make Next Up personal** — Add per-series audio and subtitle preferences, a reorderable watch queue, named timestamp bookmarks, recap of unfinished items and possible episode gaps. Allow corrections for specials, double episodes and ambiguous filenames. Never rename media silently.
3. **Protect playback** — Give playback priority over indexing, thumbnail generation and background verification. Pause speculative work on low disk or constrained networks. Test seeking, subtitle jumps, track changes and mpv fallback during active transfers.
4. **Carry the same experience into reading** — Named page and passage bookmarks, jump back after following search results and a unified Continue shelf for shows, books and documents. Preserve reader position independently of video progress.

**Code anchors** — [show grouping](../desktop/tvshows.py), [player controls](../desktop/ui/app.js#L4632), [reader](../desktop/ui/reader.js) and [playback](../desktop/playback.py). Keep external lookups user initiated.

### 06 · Recovery Center and two-PC safety

- Show latest successful snapshot, last verification, pending metadata changes, unresolved conflicts and audit coverage. Keep existing snapshot safeguards. Explain library recovery separately from the availability of Telegram media.
- Restore a copy into an isolated temporary database. Check integrity, compare counts, sample references and report differences in folders, names, custom artwork, tags, notes, hidden items and favorites. Offer a dry run with no live writes. A missing message is a finding to investigate.
- Simulate two PCs editing the same vault offline. Show both versions for conflicting annotations or moves. Preserve the newer snapshot guard and local annotation protections in [vault storage](../desktop/vaultstore.py#L703). Require a recoverable pre-change snapshot and explicit approval before applying a merge.
- Add an optional metadata export and redacted support report. Exclude session data, PINs, tokens, URLs, file names, paths and personal media from diagnostics. No background telemetry.

### 07 · Android follow-through

Adopt validated transfer states, search results, conflict explanations and watch preferences with mobile navigation and touch controls. Exercise device lock, slow connectivity, app suspension, reconnect and libVLC playback. Keep Windows-only browser, filesystem cleanup and native handle operations behind platform checks. Ship mobile changes separately.

## 7. How to keep each release safe

**Proposed targets** — First measure 2.6.59 on the same machine. Use synthetic catalogs of 10,000 and 100,000 items, 500 scan candidates, 150 transfer records and two vaults. Compare repeated runs against that baseline. These are targets for acceptance, not claims about current speed.

| Area | Proposed gate |
| --- | --- |
| Data integrity | Zero unintended removals, silent reuploads or wrong-vault writes in the fault matrix. Zero completed-without-proof states for automatic cleanup. |
| Local footprint | No managed source, upload or staging file left after successful verified cleanup in isolated fixtures. All retained bytes explained after a fault. Measure playback cache separately. |
| Responsiveness | Aim for warm folder display within 300 ms and first local search results within 500 ms at the 95th percentile on the reference PC. Measure at least 30 runs and reject a regression over 10% in startup, seek time or transfer throughput without investigation. |
| Recovery | Interrupt each transition and repeat with blocked network, low disk and a locked vault. Reopen twice to prove recovery is safe to repeat. |
| Accessibility | Every new action usable with keyboard and visible focus. Labels remain legible at 200% scaling and with motion disabled. |

**Test and release sequence**

1. Run the full offline suite and new fault tests. Independently reproduce old failures on the baseline and confirm the fixed behavior on the actual candidate checkout. Record commit, diff, build and test logs.
2. Run packaged headless Windows tests with generated media and isolated app data. Cover sign-in and lock boundaries, vault switching, uploads, split/join, resume, browser features, cache protection, copy/move/undo, search, OCR, duplicates, filing rules, activity, playback, viewers, snapshot handling and updater notes. Use test doubles where a service is unavailable and label those results.
3. For shared changes, run Android build and smoke checks. Confirm mobile and upload-disabled configurations do not expose desktop-only controls. Test the bot separately only if a shared contract changes.
4. Before release, use approved disposable live test files only. Verify a new upload and a duplicate, compare downloaded test bytes, inspect the intended folder and confirm exact local leftovers. Keep headless logs free of personal content. A simulated Telegram response alone cannot pass this gate.
5. Use additive migrations, pause jobs and back up the executable and affected application data consistently before upgrade. Rehearse upgrade and rollback on copies. Disable new cleanup if evidence is incomplete. Never re-enable unsafe legacy deletion as a fallback. Reconcile new work before opening an older client.
6. Verify installer and standalone builds, checksums, update discovery and **What’s New** from the previous version. Keep every earlier release and asset downloadable. Publish only after independent sign-off and release authorization. No existing tag gets replaced.

## 8. Next coding handoff

**First assignment** — Implement 00, then 01A–01D in small reviewable changes on a branch based on the verified checkout. Start with the two P0 reproductions. Preserve automatic browser behavior and explicit consent for Windows Downloads. Deliver the Windows build, full test results, before/after file inventory and migration evidence for independent review. Stop before publishing or installing.

**Deferred decisions** — Revisit full readback by default after measuring network cost. Consider scheduled vault health checks, additional watched folders with explicit per-folder consent and a signed update channel after the recovery and rollback gates are in place. Avoid automatic media pinning, silent overwrites and unattended deletion of originals outside the managed inbox.
