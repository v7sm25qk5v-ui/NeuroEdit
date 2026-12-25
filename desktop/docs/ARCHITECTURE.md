# NeuroEdit desktop architecture

Moved unchanged from `desktop/CLAUDE.md`, which keeps only the rules. Paths are under
`desktop/src/neuroedit_desktop/` unless noted. Read the section for the area you are changing.

## Big-picture architecture

### Process and threading model

- Single `QApplication` process. UI on the main thread.
- SAM (PyTorch + transformers) runs on background `QThread`s via four worker
  `QObject`s in `ui/sam_workers.py`: `SamProbeWorker`, `SamSegmentWorker`,
  `SamPropagationWorker`, and `SamDownloadWorker`. `ui/sam_workflow.py` owns the
  `MainWindow` orchestration methods for probing, setup, segmentation,
  propagation, re-track, and weight cleanup. `ui/main_window.py` re-exports the
  workers for import stability. Each emits `progress(str)` and `finished(...)`.
  Workers wrap calls into `sam_backend.SamBackend`.
- Because torch import + first weight download can take tens of seconds, every
  long-running stage is paired with a 500 ms heartbeat timer
  (`_start_sam_heartbeat` / `_tick_sam_heartbeat`) that appends elapsed
  seconds to the SAM panel status — this is what proves the app is alive
  during the cold start.

- Workers are destroyed only on the GUI thread, after their `QThread` has
  stopped (`_export_thread_finished`, `_media_import_thread_finished`,
  `_sam_thread_finished`). Never connect a worker's `deleteLater` to its own
  `finished` or its thread's `finished`: Qt then deletes it on the worker thread
  while Python drops it on the GUI thread, which crashed exports.
- A worker thread that may be the first to import OpenCV calls
  `video_probe.preload_cv2()` first. A plain `import cv2` holds the GIL for
  seconds on the first launch after an install and freezes the window.

### Rendering pipeline (the part that bites macOS newcomers)

A widget-on-top-of-`QVideoWidget` overlay is **broken on macOS Metal** —
QtMultimedia's native surface paints over the overlay. The fix is to keep
everything in one `QGraphicsScene` owned by `VideoGraphicsView`:

- `QGraphicsVideoItem` (z=0) — receives output from `QMediaPlayer`. A second,
  hidden one (`cue_video_item`) belongs to the cue player (see below);
  `swap_video_items()` trades them at a cut.
- `QGraphicsPixmapItem` (z=5) — shown for image clips; hidden for video clips.
- `AnnotationGraphicsItem` (z=10, custom `QGraphicsObject`) — paints
  annotations, SAM points, slides (when not in overlay mode), and the fade
  overlay. Coordinates inside it are **normalized 0..1 multiplied by `_size`**,
  which is set from `nativeSizeChanged` for video and `pixmap.size()` for
  images. Slide title/body rectangles use the same normalized convention.

The monotonic time-tick path (`_tick_timeline_playback`) is authoritative for
`current_time` during all playback. `QMediaPlayer` renders video but its
`positionChanged` events do not drive the playhead while playback is active;
screen recordings can have sparse variable-frame-rate timestamps that would
otherwise make the timeline pause and jump. When `clip.media_type == "image"`,
the player source is cleared and the pixmap item is shown. Don't try to feed
image paths into QMediaPlayer. Full-frame slides pause video, but slides with
`overlay=True` must leave the underlying video playing while the annotation
layer paints the slide above it.

Instant cuts: within `CUE_LEAD_S` (3 s wall clock) of a cut that would need a
seek or a new source, `_maybe_cue_next_clip` loads the next clip into
`_cue_player`, **paused** (a stopped player does not decode on seek), at its
`trim_start`, on `cue_video_item`. At the cut `_take_cue` swaps the players,
their audio outputs and the two surfaces, then plays: about 5 ms instead of
0.5-0.9 s of frozen picture on long-GOP footage. Never move a player's video
output to the other surface instead: Qt's FFmpeg backend seeks again when the
output changes, which brings the stall back (measured 649 ms). Contiguous cuts
within one file need no cue. A cue that doesn't match the clip (edited, not
ready, or playhead > `CUE_MAX_LATE_MS` past it) falls back to the seek path.
Signals from the cue player are ignored unless it is `self.player`.

### State, persistence, and undo/redo

Save As (`_save_project_as`) uses one standard Save dialog
(`_ask_save_destination`). The typed name becomes the folder
`<location>/<name>/project.json`; the last parent folder is remembered in
`storage/lastSaveParent`.
- `_migrate_managed_assets(..., copy_file=...)` validates and **plans** the
  copies without doing them.
- `project_copy.copy_files` runs on a worker thread behind an
  application-modal `QProgressDialog` (`_run_save_copy`, which spins a local
  `QEventLoop`, so callers stay synchronous). It clones on APFS, otherwise
  copies in 8 MB chunks with Cancel. It copies mode and times only: copying
  `st_flags`, as `copy2` does, fails on iCloud dataless files.
- `project.json` is written only after every copy succeeds. Cancel or an error
  removes only files the save created.
- Undo/redo snapshots are rewritten against the set of copies
  (`_migrate_history_payloads(..., copied)`), never copied per snapshot. The old
  per-snapshot copy re-copied every imported video once per undo step and froze
  the app.
- A free-space check runs first, and `closeEvent` refuses to close while
  `_save_in_progress` is set.

- `models.py` is the single source of truth for all serializable state. Every
  user-editable thing is a dataclass with `to_dict`/`from_dict` round-tripping
  through `ProjectState`. Adding new fields is fine **iff they have defaults**
  — `from_dict` does `Cls(**data)`, so old saves and old undo snapshots will
  break loudly otherwise.
- `project_store.ProjectStore` writes `project.json` plus sibling directories
  `masks/`, `audio/`, `stills/`. Default autosave path is
  `~/Documents/NeuroEdit/Autosave/`. Autosave runs every 2 s when `dirty`.
- Undo/redo is **compact JSON snapshots of the entire `ProjectState`**, not
  per-field patches. Every `_mark_dirty` / `_mark_project_dirty` pushes a byte
  payload (caps: 50 entries and 64 MiB). `_apply_snapshot` decodes it, rebuilds
  via `ProjectState.from_dict`, and reloads the active clip. The `_restoring`
  guard prevents undo-during-undo from duplicating history.
- `QSettings("NeuroEdit", "Desktop")` is used for app-level prefs (tutorial
  seen flag etc.) — separate from the project file.

### Module map (what lives where)

- `models.py` — every dataclass + `to_dict`/`from_dict`. Split clips persist
  source-in/source-out limits so adjacent pieces cannot reuse the same frames.
  `ProjectState.ripple_after` shifts only timeline items downstream of a
  trim/delete delta, preserving unrelated intentional gaps; the separate
  `arrange_clips_without_overlap` helper still resolves overlap/reorder cases.
  **Storyline moves (2026-11-20, FCP "connected clips"):** the storyline is clips +
  inserted slides (+ legacy full-frame slides filling a gap). Dragging a clip calls
  `reorder_storyline` (`storyline_insert_index`, `storyline_move_preview`): items are
  re-laid back to back, and everything *connected* to an item moves by that item's
  shift. "Connected" (`connected_to_span`) means it starts under the item: markers,
  finite labels (+ mask frames), cover/overlay slides, captions with no narration,
  and audio tracks lying entirely inside it (with their linked captions).
  Whole-timeline labels and narration spanning several items stay put. Redactions
  are excluded and still go through `move_redactions_with_clips` (never moved
  twice). An opening title (inserted slide at 0:00) stays first when a clip is
  dragged to the very front. Inserted-slide drag/place carries what sits over the
  slide (`_carry_riders`). Live preview moves clips and slides; labels/markers jump
  on drop. `tests/test_storyline_move.py`.
  Full slides are either inserted (`Slide.insert`: they own a gap in the video
  storyline, so clips after them play later) or cover (drawn over footage,
  which is hidden). `insert_gap`, `slide_insert_point` (snaps to clip edges
  within `INSERT_SNAP_SECONDS`/`INSERT_SNAP_PX`), `insert_slide`,
  `remove_slide_gap`, `move_inserted_slide`, `place_inserted_slide` and
  `resize_inserted_slide` keep that gap in step; `compact_clip_positions` also
  keeps a slide-filled gap before the first clip.
- `project_store.py` — JSON load/save with atomic temp-file rename.
- `sam_backend.py` — model loading, frame extraction (OpenCV), and SAM3 with
  SAM1 (`facebook/sam-vit-base`) fallback. Uses `inspect.signature` to filter
  kwargs for cross-version model compatibility.
- `video_probe.py` — fast `probe_video(path) → (duration, w, h)` via ffmpeg.
- `media_convert.py` — `.mpg`/`.mpeg` (MPEG program streams) are converted on import
  to an H.264 MP4 working copy in the project's `media/` folder
  (`<stem>.neuroedit-<12 hex>.mp4`; the original is never modified). Without it
  Qt's player shows the next keyframe after a paused seek (up to ~0.5 s late) and
  OpenCV repeats one frame for the first ~0.5 s, so preview and export disagree.
  The copy is deinterlaced (flagged frames only), square-pixel, metadata-free.
  Close-time cleanup deletes only files with that name pattern (and stale
  `.neuroedit-convert-*` temps); `ProjectStore.open` re-points clips at
  `<folder>/media/<same name>` when a project folder was moved or copied.
- `exporter.py` — timeline → ffmpeg composition (export pipeline). Since
  2026-11-18 (`docs/export-review-2026-11-18.md`):
  - **Checks before encoding:**
    - hydrates iCloud-evicted sources with a cancellable "Downloading … from iCloud…" step;
    - verifies the destination folder is writable;
    - checks free space (final + temp segments, plus `SPACE_MARGIN_BYTES`).
  - **Progress:** ffmpeg runs with `-progress pipe:1`. `_run_ffmpeg` reads stdout on a thread and
    sends stderr to a temp file. Progress is monotonic: video 1–95% (1–90% with audio), then the
    final pass to 99%. The message is "Exporting… m:ss of m:ss".
  - **Cancel:** `kill()`s ffmpeg (SIGTERM made it finish the faststart rewrite).
  - **Final pass:**
    - the join and the audio mix are ONE ffmpeg pass, written to a hidden
      `.<name>.neuroedit-partial` in the destination folder and then `os.replace`d (atomic);
    - `+faststart` is applied only to that final file;
    - a single segment with no audio is encoded straight into it.
  - **Errors:** failures raise `ExportError(message, details)`. `str()` is plain language naming
    the clip; the raw ffmpeg text goes in `.details`.
  - **Temp cleanup:** `sweep_stale_export_temp()` runs on a daemon thread at startup (`__main__.py`).
  - **Speed:** the speed limit is the VideoToolbox encoder (~190 fps at 1080p on an M3 Pro, about
    6× realtime). Parallel encodes give no gain. libx264 is *slower* on real (noisy) footage and
    its files are much larger. Don't switch encoders or parallelise segments without
    re-measuring on noisy footage.
  - **Audio-mix input `-ss`** was tried and rejected: MPEG-TS sources with a non-zero start time
    mixed differently.
- `export_plan.py` — shared by the export sheet and the exporter:
  - quality presets (`QUALITY_PRESETS`, keys `1080p`/`720p`/`4k`);
  - `video_bitrate_bps`, which is the VideoToolbox bitrate and so also the file-size estimate;
  - the encode-time estimate (learned pixel rate in QSettings `export/pixelRate`);
  - `automatic_fps` (snaps probed source rates; never opens a dataless file);
  - `readable_export_name` and `unique_export_path` (never overwrite by default).
- Exporter loading is deferred until export, still capture, or export-settings
  creation; keep that on-demand boundary intact. Live captions stay eager because
  `ui/canvas.py` uses them during normal preview, and torch remains lazy.
- `ui/main_window.py` — `MainWindow`; the unused legacy `TimelineWidget` was
  removed after a repository-wide reference check on 2026-07-06. High-level app
  wiring lives here. It re-exports extracted UI classes where compatibility
  requires it.
- `ui/sam_workflow.py` — `SamWorkflowMixin`, containing `MainWindow`'s SAM
  backend probing, setup/download, segmentation, propagation/re-track,
  heartbeat, and weight-cleanup orchestration.
- `ui/main_window_utils.py` — pure helper/constants split out of `MainWindow`:
  mask palette, supported media extensions, time/color formatting, SAM
  propagation-window math, and orphan-mask cleanup. `main_window.py` re-exports
  these names for compatibility.
- `ui/branding.py` — header/About identity helpers: theme-matched SVG mark
  rasterization and bundled Space Grotesk wordmark font loading. Also
  `ApertureMark` (the logo as an iris that opens) and `StartupSplash`, which
  `__main__.main()` shows while `MainWindow` imports; it never delays the window. `main_window.py`
  imports these helpers so existing compatibility imports keep working.
- `ui/export_worker.py` — background export execution. The exporter import stays
  inside `ExportWorker.run()` so importing the main window does not load ffmpeg
  composition code. `main_window.py` re-exports the class for compatibility.
- `ui/export_workflow.py` — `ExportWorkflowMixin`, containing `MainWindow`'s MP4
  export, caption export, export history, reveal, progress, and report-writing
  controller methods.
  - **Entry points:** ⌘E (File ▸ Export Movie…) and the Export button both open the one export
    sheet (`ExportDialog`).
  - **Background export:** nothing is modal while it runs. The user keeps editing, because the
    worker exports a snapshot. The Export button doubles as the progress pill ("Exporting 42% ·
    1 min left"); clicking it while exporting offers Cancel Export.
  - **Success:** an `ExportToast` card below the Export button (Review video, Show in Finder; 10 s,
    paused while hovered), plus `QApplication.alert`. It must never take focus.
  - **Failure:** one box with Details and Try Again, which reruns the same snapshot.
  - **Report:** written to `<project folder>/Export Reports/`, never beside the MP4 (it is not
    de-identified).
  - **Worker signal:** `ExportWorker.finished` carries 4 args, the last being `details`.
- `ui/history.py` — `HistoryMixin`, containing `MainWindow`'s dirty-state,
  autosave, compact undo/redo snapshot, history-size bookkeeping, and snapshot
  restore controller methods.
- `ui/canvas.py` — `VideoGraphicsView` and `AnnotationGraphicsItem`.
- `ui/sam_workers.py` — SAM worker QObjects.
- `ui/sam_panel.py` — SAM controls, tracked-mask list, and propagation settings.
  `main_window.py` re-exports `SamPanel` for compatibility.
- `ui/labels_panel.py` — annotation list, selected-annotation inspector, and
  built-in/custom label presets. `main_window.py` re-exports `LabelsPanel`.
- `ui/dialogs.py` — SAM setup, storage location, PHI review, the export sheet
  (`ExportDialog`), and export history dialogs. `main_window.py` re-exports
  these names for import stability.
  - **The export sheet** holds quality (live size and time estimate), audio, captions, More
    options (frame rate "Automatic", audio quality), name + folder (remembered in
    `export/lastFolder`), the inline privacy gate, and a non-blocking suggestions list.
  - **The gate** is the old `ExportChecklistDialog` folded in. PHI review, de-identification
    and consent are required, and the caption-text check is required when burning captions.
    The audio item warns but never blocks.
  - **Collapsed state:** when the required items are already confirmed they collapse to one
    "✓ … confirmed" line. Edits reset them via `_mark_dirty(review_relevant=True)`, so this is
    as strong as the old pre-ticked boxes. An unticked required item can never be hidden.
  - **Gotcha:** `export_suggestions` filters `project_preflight_warnings` by message prefix
    (`_GATE_WARNING_PREFIXES`). If you reword those warnings, update the prefixes; a test
    catches drift.
  - **Per-project choices** live in `ProjectState.export_preferences`.
- `ui/editor_panels.py` — `TimelineCanvas` + `RichTimelineWidget` (the actual
  scrollable timeline with trim handles, fade controls, cut), plus
  `SlideEditorPanel`, `SlidePreview`, `TipsPanel`, `AudioPanel`. Cut splits a
  clip into two pieces sharing the same source path.
- `ui/tutorial.py` — `TutorialOverlay` coach-marks. Steps resolve target
  widgets at display time and can prepare the next hands-on action with
  `on_enter`; an action-selection step must not preselect the same control it
  asks the user to click.
- `ui/styles.py` — color tokens + global QSS. `set_symbol` uses macOS SF Symbols and keeps
  the text label elsewhere; `motion_enabled` gates every UI animation.
- `ui/audio_waveforms.py` — real peak envelopes for timeline audio blocks, decoded
  with ffmpeg on one background thread. The exporter import stays inside the worker.

### Tool routing in `VideoGraphicsView`

A single `mousePressEvent` dispatches by **panel context first, then
`project.active_tool`**:

1. Slides panel open + click in slide title/body rect → drag slide text.
2. `sam` tool → emit point.
3. `rect` / `ellipse` / `arrow` / `redact` → drag-to-create with live preview.
4. `text` → click-to-place.
5. `select` → hit-test annotations: handle drag → resize, body drag → move.

A completed move/resize (select-drag or slide-text drag) emits
`VideoGraphicsView.edit_committed`, which `MainWindow._commit_canvas_edit` turns
into exactly one undo snapshot. During the drag only `annotation_mutated` fires
(marks dirty + light refresh, no history) so the gesture is a single undo step.

Selection state lives on `project.selected_annotation_id` (round-tripped via
undo). `LabelsPanel` and `VideoGraphicsView` both read/write it and re-sync
each other through signals.

### PHI redaction & de-identification

The `redact` annotation type is the PHI tool. It reuses rect geometry but is
treated specially everywhere:

- **Defaults (`_build_drag_annotation`)**: opaque black, `frame_time=0` +
  `ann_duration=0` so it covers the **whole timeline** by default (over-redact
  is the safe default; shorten the window in the Labels panel if needed).
- **Always burned last and on top.** Both the live canvas
  (`AnnotationGraphicsItem._paint_redactions`) and the exporter
  (`ProjectExporter._paint_redactions`) draw redactions opaque in a final pass,
  after every other annotation and the fade — never via the normal shape path
  (which `continue`s on `redact`). Don't move redaction painting earlier.
- **Forces re-encode.** Because a redaction is a visible annotation,
  `_segment_needs_render` returns True for any segment it overlaps, so the fast
  ffmpeg-only path (a scale/re-encode of the source with no painting; nothing is
  stream-copied) can't emit original PHI frames. `tests/test_redaction_export.py`
  locks both properties (pixels blacked out + segments re-rendered).
- **Take Still** reuses `_render_frame`, so captured stills inherit redactions.

Other PHI safeguards:
- **Metadata is stripped** from every ffmpeg output (`-map_metadata -1
  -map_chapters -1`) so source creation time / device / GPS never reach the MP4.
- **Source audio** can be dropped on export via
  `ExportSettings.mute_source_audio` (export sheet → "Remove original clip audio",
  on by default); narration added on the Audio panel is kept.
- **Export report** (attestations, counts, preflight) is written to the project's
  `Export Reports/` folder, never next to the shared MP4.
- `project_preflight_warnings` nudges toward the Redact tool when reviewable
  media exists, PHI review isn't confirmed, and no redactions are present.

## In-app updater (2026-11-17, v0.5.19-alpha)

`update_release.py` validates the fixed GitHub release/asset schema and versions;
`update_service.py` handles Qt HTTPS and streaming digest verification;
`update_install.py` stages and hands off platform installation;
`ui/update_dialog.py` is presentation only; `ui/update_workflow.py` coordinates
explicit user actions with the normal save/close flow. No startup network check.
Read `docs/IN_APP_UPDATES.md` before modifying updater, build-tag metadata, or
installer restart behavior. Keep helper launch after all save/close rejection
branches and before native worker shutdown can force process exit.
