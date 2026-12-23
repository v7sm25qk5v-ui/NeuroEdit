# NeuroEdit 1.2.2 code and editing workflow review

December 11, 2026 · Local checkout `2517394` · Apple Silicon macOS

**Fix project preservation first.** Opening and closing a moved project deleted its local segmentation masks. Cancelling Save As into an existing project left that project pointing at replacement audio. Both occurred with disposable projects through the normal editor commands. The next priorities are detecting incomplete exports and letting the editor inspect the footage during guided review.

## Findings in implementation order

### 1. Opening and closing a moved project can delete its masks

**High · Reproduced on macOS.** I saved a project with one static mask and one tracked-mask frame, renamed the project folder, then used File → Open and closed the editor. Both PNGs existed in the new folder before close. Neither existed afterward. In a separate move, all four managed files were present on disk, but the saved paths for narration, a slide still, a static mask and a tracked frame all pointed to the old folder.

Open repairs only specially named converted video copies. Close compares the current folder's mask files with absolute paths from the project and history, then deletes files it considers unused. Relink covers clips, audio and slides but offers no repair for masks. Until corrected, use **Save As into a new, empty folder** to relocate projects with masks. [Project open](../../src/neuroedit_desktop/project_store.py#L30) · [Path repair](../../src/neuroedit_desktop/media_convert.py#L63) · [Relink](../../src/neuroedit_desktop/ui/main_window.py#L2281) · [Close cleanup](../../src/neuroedit_desktop/ui/main_window.py#L3513)

**Change and acceptance.** Resolve app-managed references against the opened project folder, including every tracked frame. Keep external footage linked as before. Suppress deletion when a managed reference is unresolved. Rename a project and also copy it while the original still exists. Open, export, close and reopen each copy. Verify it uses its own managed files and that both folders retain their referenced masks.

### 2. Cancelling Save As can change the destination project's footage or audio

**High · Reproduced on macOS.** Two disposable projects each had `audio/take-1.wav` and `audio/take-2.wav` with different contents. I used Save As, accepted replacement and triggered the copy worker's cancellation check after it completed the first file. The editor reported “Save cancelled. The project was not saved.” The destination's original JSON and second asset survived. Its first asset now contained the incoming project's bytes.

Each completed copy replaces its destination immediately. Rollback removes newly created files and has no prior bytes to restore for an existing destination. Publishing the new manifest last protects the JSON alone. [Copy and rollback](../../src/neuroedit_desktop/project_copy.py#L152) · [Save As commit](../../src/neuroedit_desktop/ui/main_window.py#L1878)

**Change and acceptance.** Stage colliding assets under fresh names and switch the manifest only after every copy succeeds, or preserve the original assets through rollback. Compare the destination manifest and every referenced asset byte-for-byte after cancellation on a later file and after a manifest write failure. Also verify a successful replacement uses the incoming media.

### 3. A panel change can overwrite a newer-format project

**High · Reproduced with a synthetic future schema.** I loaded a schema-3 fixture with an unknown project field and clip field, acknowledged the newer-version warning, selected Tips and invoked the ordinary autosave callback. The file was rewritten as schema 1 and both fields disappeared. This build understands schema 2 and writes schema 1 for ordinary-speed clips. A user can therefore lose information while inspecting a project, without choosing Save.

The loader discards unknown fields. The warning clears the loaded-version marker, selecting a panel marks the document dirty, and a repeating two-second timer writes to the original file. [Loader](../../src/neuroedit_desktop/models.py#L1159) · [Warning](../../src/neuroedit_desktop/ui/main_window.py#L1314) · [Panel selection](../../src/neuroedit_desktop/ui/main_window.py#L2713) · [Autosave](../../src/neuroedit_desktop/ui/history.py#L266)

**Change and acceptance.** Open future schemas read-only and offer Save a Compatible Copy. Keep the original byte-identical through panel switches, timer ticks, Save and close, including cleanup of assets the old version cannot interpret.

### 4. Export can succeed with frozen footage or omitted material

**High · Reproduced with real MP4 output.** I saved a two-second clip, replaced the source in place with a readable one-second cut and reopened it. The media check reported no problem. A 15 fps software export with a visible rectangle produced 30 frames and no warning. The renderer supplied 15 distinct frames in the first second and one repeated frame throughout the second. A separate export containing a valid narration track, an unreadable narration track and an absent SAM overlay also produced an MP4 with an empty warnings list.

The open check accepts any positive source duration. A failed rendered-frame read reuses the last frame. Export does not include mask assets in its source list, and an unreadable audio track is skipped silently if another stream is available. SAM masks are teaching overlays here. Opaque redaction boxes use a separate renderer. [Source check](../../src/neuroedit_desktop/ui/main_window.py#L2517) · [Frame fallback](../../src/neuroedit_desktop/exporter.py#L1168) · [Source inventory](../../src/neuroedit_desktop/exporter.py#L506) · [Mask painting](../../src/neuroedit_desktop/exporter.py#L1348) · [Audio selection](../../src/neuroedit_desktop/exporter.py#L1513)

**Change and acceptance.** Check saved trim bounds against available media, allowing for normal frame rounding. Identify unreadable requested tracks and visible mask frames by name. Stop or obtain explicit approval before publishing an incomplete result. Preserve intentional frame repetition during retiming. Test the shortened-source fixture, one bad track among good tracks, one missing tracked frame, and a valid slow-motion export.

### 5. Guided PHI Review can show the wrong section and blocks its own instructions

**High · Reproduced in the running editor.** I left the playhead at 1.0 s, marked the first clip reviewed and resumed. The dialog displayed the second clip at 5.0–7.0 s while the playhead stayed at 1.0 s. It asked me to scrub and use Redact. Its modal window offered Back, Skip and Mark Reviewed, with no transport or redaction controls.

The dialog emits its first seek during construction, before the main window connects the signal. Later navigation emits after the connection. The modal event loop blocks interaction with the editor underneath. [Stop initialization](../../src/neuroedit_desktop/ui/dialogs.py#L331) · [Seek emission](../../src/neuroedit_desktop/ui/dialogs.py#L415) · [Review launch](../../src/neuroedit_desktop/ui/main_window.py#L1541)

**Change and acceptance.** Connect the seek before displaying the first stop. Put review controls beside the preview, or provide a direct way to inspect and edit the current section and resume it. Verify first entry, resumed entry, playback, redaction and returning to the same stop. Revalidate review progress when the content changes.

### 6. Opening a saved case still blocks the editor on media checks

**Medium · Measured with injected storage latency.** Startup restore already has a background check. File → Open and Open Recent still validate clips synchronously. With 20 distinct source paths and an injected 20 ms cost per readability check, validation occupied the GUI thread for 492 ms. A queued zero-delay Qt timer did not run during the check. This measures the blocking behavior under a defined input cost. Actual storage and codec latency will vary. [Open](../../src/neuroedit_desktop/ui/main_window.py#L1685) · [Open Recent](../../src/neuroedit_desktop/ui/main_window.py#L2018) · [Existing background implementation](../../src/neuroedit_desktop/ui/main_window.py#L2557)

**Change and acceptance.** Reuse the deferred check for both explicit open paths, prioritizing the playhead source. Exercise a second Open and immediate close while checks are pending. Verify the editor repaints and results from the first case never update the second. This addresses a user-visible stall before adding concurrency to startup scanning.

## Measured optimization opportunities

| Where | Local observation | First change and verification |
| --- | --- | --- |
| Export memory | Rendering one frame from each of twelve 1920 × 1080 stills retained all twelve decoded RGB arrays, totalling **71.2 MiB**, even with 320 × 180 output. At 4K, each such array costs about 23.7 MiB. Video decoders and their last frames are also kept per path until export finishes. | Put a byte limit on decoded images and cap open decoders. Measure peak memory and file handles across distinct sources, then revisit an evicted source and compare rendered frames. [Image and decoder caches](../../src/neuroedit_desktop/exporter.py#L1095) · [Decoder cleanup](../../src/neuroedit_desktop/exporter.py#L1639) |
| Undo and autosave | With 100 brush annotations of 250 points each, committing a one-field edit took **14.0 ms** and autosaving its already-built snapshot took **48.5 ms** on the GUI thread. The indented JSON was 1.58 MB. Figures are warm medians over seven edits to a temporary local project. | Start with serialization and disk writing for autosave. Use a stable snapshot and ordered writes so an older save cannot overwrite a newer one or clear its dirty state. Repeat during playback and verify close waits for the newest revision. [Undo](../../src/neuroedit_desktop/ui/history.py#L154) · [Autosave writer](../../src/neuroedit_desktop/project_store.py#L71) |
| Inspector refresh | A full synchronous refresh took **3.0 / 4.5 / 10.0 ms** with 10 / 200 / 1,000 clips and the same number of labels. At 1,000 each, rebuilding the media list alone took 3.4 ms and the label list 2.3 ms. These are warm seven-call medians excluding deferred painting. Label-slider ticks call this path while the gesture is open. | Update the selected row and preview during a gesture. Refresh other panels when their data changes or they become visible. Verify selection, scroll position, undo coalescing and the first paint after changing panels. [Gesture path](../../src/neuroedit_desktop/ui/main_window.py#L3371) · [Panel fan-out](../../src/neuroedit_desktop/ui/main_window.py#L1206) · [Label list](../../src/neuroedit_desktop/ui/labels_panel.py#L308) |

The existing backlog also identifies per-playhead filmstrip keys, repeated clip scans and per-frame mask decoding. Keep those candidates for a playback/export profile with representative projects. The measurements above give a reason to prioritize open responsiveness, memory and autosave first. [Existing optimization backlog](../../../TODO.md#optimization-backlog)

## Editing experience in four steps

These captures show the current Qt widgets with synthetic media and isolated preferences. The editor was rendered at 1440 × 900. The first-run tour was marked seen.

1. **Start and import — clear entry.** Add Video Files is prominent and the nearby text explains that files stay in their current folder. The empty preview gives no cue that it accepts a drop. A short “Drop video or images here” prompt could make direct import discoverable without adding another action.

   ![Empty editor with Add Video Files in the Media Explorer](01-editor.png)

2. **Edit the timeline — usable with a pointer, harder from the keyboard.** The still and the following video landed in order with an import confirmation. The toolbar already needs horizontal scrolling at this size. Keep frequent controls visible and group fades together. The timeline canvas uses click-only focus. Give it a Tab stop, keyboard item traversal and an announced selection, then test a keyboard-only clip selection and split. “Next frame” also advances by a fixed 1/30 s. At normal speed that crosses two source-frame intervals on 60 fps material. Define the stepping clock and check adjacent frames with 25, 30, 60 fps and retimed clips. [Timeline focus](../../src/neuroedit_desktop/ui/editor_panels.py#L352) · [Transport action](../../src/neuroedit_desktop/ui/main_window.py#L2792)

   ![Imported still and video with timeline transport and partially visible fade controls](02-timeline.png)

3. **Review a section — inspection is interrupted.** The dialog names the clip and gives its time range. Here it resumed at the correct checklist item while the editor remained at the previous playhead position. Finding 5 covers the interaction and its acceptance checks.

   ![Guided review asking the user to scrub the Motion clip at five to seven seconds](03-guided-review.png)

4. **Export — clear defaults, but choices are lost on the review detour.** The sheet shows the destination, estimated output size, audio choice and required confirmations together. I entered a custom filename, changed folders and selected 256 kbit/s and 4K, then followed its guided-review route. The rebuilt sheet retained 4K but restored the project name, previous folder and 192 kbit/s. Preserve the in-progress sheet values for this invocation and refresh review state from the project on return. Test both completion and pausing the review. [Sheet rebuild](../../src/neuroedit_desktop/ui/export_workflow.py#L102) · [Saved choices](../../src/neuroedit_desktop/ui/dialogs.py#L808) · [Guided-review action](../../src/neuroedit_desktop/ui/dialogs.py#L938)

   ![Export sheet showing size, audio, filename, destination and privacy confirmations](04-export.png)

## Release confidence and scope

**Local verification.** Ruff passed across `src`, `tests` and `scripts`. All **981 tests passed in 106.87 s** with the release-pinned runtime and test dependencies, Python 3.13 and normal macOS folder permissions. Both warnings came from deprecated mouse-event access in the tutorial. An earlier sandboxed run had six export-button assertion failures because the default Movies folder was unwritable. Give those six tests an explicit temporary export folder so their results depend only on the privacy controls they exercise.

**Encoder fallback.** A one-second synthetic export failed in the sandbox because FFmpeg listed VideoToolbox but macOS denied session creation. A native export with the same dimensions succeeded, and software encoding worked for the media-integrity probes above. The app currently chooses the encoder from the listing and retries the same choice. If session creation fails, attempt libx264 once and preserve cancellation and output-file handling. An injected encoder-initialization failure can verify recovery independently of the test machine. [Encoder selection](../../src/neuroedit_desktop/exporter.py#L904) · [Retry](../../src/neuroedit_desktop/ui/export_workflow.py#L335)

The v1.2.2 release record reports **981 macOS passes** and **953 passes, 20 failures and 8 skips on Windows** for the tag. Windows tests are informational and can fail while the installer ships. Build a small blocking Windows check for open, save, relink and software export, using Windows paths and a writable temporary destination. Triage the remaining failures into test assumptions and application defects before expanding that gate. [Release evidence](../releases/v1.2.2-verification.json) · [Quality workflow](../../../.github/workflows/quality.yml)

The review followed project storage and recovery, import and relink, history, timeline and inspector updates, SAM asset handling, review, export and release checks. Reproductions used the current source, local synthetic assets, offscreen PySide6 widgets and real FFmpeg output. Visual and keyboard findings still need native assistive-technology testing. Windows runtime, microphone capture, real SAM inference, installer/update restart and performance on actual surgical cases were outside the local verification.
