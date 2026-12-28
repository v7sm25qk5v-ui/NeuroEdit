# NeuroEdit Roadmap TODO

This roadmap tracks product work after the current alpha baseline. Keep items
small enough to verify, and move completed implementation details into release
notes or docs instead of expanding this file indefinitely.

Ordering rationale: ship a verified alpha first (P0), then close the editing
gaps users hit in every session (P1), then make SAM results feel like real
project assets (P2) since SAM is the differentiating feature, then deepen the
PHI story (P3) which is the trust-critical feature for clinical users. Captions
and export polish (P4) widen the audience. Stryker/DICOM (P5) is the largest
bet and stays parked until sample data and a design pass exist.

## Optimization Backlog
_(automation-maintained — new findings appended below, checked off when implemented)_

- [x] **Timeline reordering, wheel navigation, overlapping labels, split names,
  and playback flashes.** Fixed 2026-09-07, with drag behavior revised after
  user feedback: explicit reordering compacts the primary video storyline, and
  clip dragging previews a change in order before release. Saved clip positions
  and gaps are preserved on load. Full-frame still
  intervals remain because they are visible content. Release commits one
  undoable move; edge scrolling reaches offscreen positions, and short clips
  have accurate hit targets. Wheel scrolling
  pans time (Shift scrolls label rows); overlapping labels use separate rows
  with explicit Hidden states; split names retain the source name; and video
  playback reuses same-file sources and holds the last frame across decoder
  resets/source changes. See the dated handoff for verification and limits.

- [x] **2026-09-05 multi-agent stability and efficiency review.** Fixed saved-mask
  cleanup, failed-close autosave recovery, Save As errors/same-file copies,
  export cancellation and encoder cleanup, fractional-cut export timing,
  SAM source/timeline mapping, ripple caption/mask synchronization, and the
  deferred exporter import boundary, and native-preference isolation in tests. See
  [review evidence and follow-ups](desktop/docs/CODEBASE_REVIEW_2026-09-05.md).
- [x] **Stale SAM completion after same-project edits during inference.** Fixed
  2026-09-06: segmentation and propagation now capture a document-content hash
  when a job starts and discard generated masks if the project content changes
  before completion. Playhead-only movement still stays allowed, and stale mask
  files are unlinked instead of being attached to the edited timeline.
- [x] **Paused-preview synchronization after undoing a trim on the same source file.**
  Fixed 2026-09-07: undo/redo snapshot restore now compares the active clip's
  playback window, not only its source path, so same-source trim restores reload
  and seek the paused preview to the restored source offset.

- [x] **Timeline end, label navigation, and captured-still defaults.** Fixed
  2026-09-02: the timeline canvas now ends at the final playable project item
  instead of reserving trailing edit space; labels/annotations appear as
  duration-aware blocks in their own clickable timeline lane; and Take Still
  creates an image slide without centered default title text.
- [x] **Captured stills distorted when their source frame was not the project aspect ratio.**
  Fixed 2026-09-02: image slides now preserve their source aspect ratio in both
  preview and export, with the slide background filling any letterbox or
  pillarbox area.
- [x] **External-drive video folders were not an explicit import workflow.**
  Fixed 2026-09-02: File and Media Explorer now expose **Link Video Folder
  (Keep Files in Place)**. NeuroEdit adds supported videos directly from the
  selected folder by reference, roots the file browser there, and keeps those
  external paths through project save/reopen without copying the videos into
  project storage. Folder linking intentionally scans only the selected
  folder, not nested directories or an entire drive tree.
- [x] **Media Explorer import buttons did not match the keep-in-place wording.**
  Fixed 2026-09-04: the Media Explorer's video file and folder-link buttons now
  use the same explicit **Keep in Place** wording as the File menu and docs, so
  external-drive imports consistently communicate that source videos are linked
  by reference rather than copied.
- [x] **Native file/folder chooser titles still used older stay-in-place wording.**
  Fixed 2026-09-05: the Add Video Files and Link Video Folder dialogs now use
  the same **Keep in Place** wording as the menu actions, Media Explorer
  buttons, and reference-import documentation.

The primary open code-health/runtime work lives in **P4.5** (modularize the
`main_window.py` dialog/MainWindow split, reduce undo-snapshot serialize cost,
audit cold-start imports). The items here are smaller, fresh findings surfaced
by the optimization automation; they are not duplicated into P4.5.

- [x] **iMovie-style split/trim and still-annotation correctness.** Fixed
  2026-09-01: Split Clip now has Command-B plus canvas-scoped playback/frame
  shortcuts; split segments retain hard source bounds; trim/delete ripple later
  timeline content and immediately update total time; markers no longer extend
  playable duration; captured stills accept and render annotations in preview
  and export; the exposed Brush tool now creates real freehand highlights; and
  the tutorial no longer preselects Rectangle before asking the user to click
  it and now includes Brush practice.

- [x] **Project, export, SAM, and release-integrity review fixes.** Fixed
  2026-07-11: project switches now confirm unsaved work and reseed undo history;
  Save As stages the new project and migrates app-managed assets; media/content
  changes invalidate PHI attestations; VFR export/SAM use media timestamps;
  SAM output names are collision-resistant and stale results are discarded;
  export refuses missing or source-overwriting media and atomically replaces an
  audio-muxed output. Project-library thumbnails require de-identification
  confirmation. Installer messaging now accurately declares SAM source-build
  support, and tagged release builds wait for lint/test quality gates.

- [x] **Stale project-library thumbnail could survive a failed refresh.** Fixed
  2026-08-09: when a cached `.neuroedit-thumbnail.jpg` is older than
  `project.json`, the thumbnail worker removes it before invoking ffmpeg and only
  emits a refreshed thumbnail after a successful command. This prevents a stale
  derived preview from being reused after media or de-identification state
  changes when thumbnail regeneration fails.

- [x] **Project Library used source duration for trimmed-case previews.** Fixed
  2026-08-13: recent-project metadata now reports the timeline content end
  across clips, audio, and slides instead of summing raw source durations, and
  thumbnail generation seeks inside the first clip's trimmed source range. This
  keeps the library row duration and derived preview aligned with what the
  reviewer will actually see after opening a trimmed project.

- [x] **Export preflight missed non-clip source media.** Fixed 2026-08-19:
  exports now apply the same missing-media and source-overwrite guard to
  narration audio tracks and slide image/still assets that already protected
  timeline clips. This prevents a missing narration/still from silently changing
  the exported case, and prevents saving an MP4 over an app-managed still or
  audio source.

- [x] **Readiness warnings were clip-only for privacy attestations.** Fixed
  2026-08-20: export-readiness warnings now require consent, de-identification,
  and PHI review for any reviewable media surface — clips, slides/stills, or
  audio — matching the guided PHI review and export checklist. Slide/still-only
  exports also get the same no-redaction-box reminder that clip-based exports
  already received.

- [x] **Zero-duration slides extended export duration but rendered black.**
  Fixed 2026-08-21: the exporter now uses one effective slide-duration floor
  for content duration, timeline segment boundaries, and slide lookup, so
  legacy/corrupt zero-duration slides render during the minimum export span
  instead of padding the output with black frames.

- [x] **Zero-duration slides exported but were invisible to preview/playback.**
  Fixed 2026-08-24: the canvas active-slide lookup, canvas time-state cache, and
  `MainWindow` playback slide lookup now use the same effective slide-duration
  floor as export and timeline duration code. Legacy/corrupt zero-duration
  slides now preview during their minimum export span instead of only appearing
  in the final MP4.

- [x] **Inactive audio placeholders blocked visual exports.** Fixed
  2026-08-22: export source-media preflight now treats only audio tracks with a
  positive duration and positive volume as required source media, matching the
  audio mux path. Muted or empty missing narration placeholders no longer block
  otherwise visual exports, while active missing narration still fails early.

- [x] **Inactive audio placeholders extended export duration.** Fixed
  2026-08-23: the export duration calculation now uses the same active-audio
  criteria as source-media preflight and audio muxing. Muted or zero-duration
  narration placeholders no longer add a silent black tail to otherwise visual
  exports.

- [x] **Inactive audio placeholders produced a false silent-export warning.**
  Fixed 2026-08-25: the export completion warning now checks only active audio
  tracks before reporting that no readable audio streams were found. Muted or
  zero-duration narration placeholders no longer produce a spurious warning,
  while active unreadable narration still warns.

- [x] **Zero-duration audio placeholders extended preview/timeline duration.**
  Fixed 2026-08-26: shared project-end-time calculation now ignores
  zero-duration audio placeholders instead of assigning them a synthetic 0.1 s
  span. Legacy empty narration tracks no longer add a silent tail to live
  preview/playback duration, while positive-duration muted tracks remain
  visible on the timeline for editing.

- [x] **Inactive audio placeholders produced false PHI/export-audio prompts.**
  Fixed 2026-08-27: export preflight, educational narration guidance, and the
  pre-export checklist now use the same active-audio criteria as export muxing:
  positive duration and positive volume. Muted or empty narration placeholders
  no longer force a spoken-PHI audio warning or audio checklist item for a
  silent export, while active narration still does.

- [x] **Audio-panel metadata edits revived zero-duration placeholders.** Fixed
  2026-09-01: the Audio panel duration control now allows and reloads `0.0 s`
  tracks without coercing them to `0.1 s`. Renaming or otherwise editing a
  legacy empty narration placeholder no longer makes it active again or
  reintroduces the false timeline, PHI, and export-audio prompts fixed in the
  inactive-audio sweep.

- [x] **Inactive audio placeholders triggered privacy-review preflight.** Fixed
  2026-09-01: export preflight warnings now treat audio as reviewable media only
  when it uses the same active-audio criteria as export muxing: positive
  duration and positive volume. Muted or empty audio-only placeholders no longer
  require consent, de-identification, or PHI review for a silent export, while
  visual media and active narration still keep those warnings.

- [x] **Stale project duration triggered false or missing marker preflight.**
  Fixed 2026-09-02: export-readiness marker guidance now checks the same
  content end used by preview and export instead of the persisted
  `project.duration` cache. Long real content still prompts for chapter markers,
  while stale duration values from inactive placeholders no longer create false
  long-video warnings.

- [x] **Stale `project_end_time` cache after undo/redo (correctness).** Fixed
  2026-06-20: `_apply_snapshot()` now clears `_project_end_time_cache` after
  replacing the project, so undo/redo cannot reuse a duration from the prior
  document state. A focused regression test restores a longer snapshot after
  caching a shorter duration.
- [x] **`_open_recent_project` lacked the early `project_end_time` cache
  invalidation its sibling open paths have (consistency / defense-in-depth,
  low priority).** Fixed 2026-06-21: `_open_recent_project` now invalidates the
  cached duration immediately after `ProjectStore.open()` swaps the project,
  matching the dialog-open and new-project paths. A focused ordering regression
  test proves invalidation happens before loaded-project validation.
- [x] **Playback loop still does two repaints per 33 ms tick.**
  `_tick_timeline_playback` (`ui/main_window.py:3241`) used to recompute
  `project_end_time()` — four full list comprehensions over
  clips+audio+slides+markers (`ui/timeline_utils.py:13`) — and unconditionally
  call both `self.timeline.refresh()` and `self.video_view.update_annotations()`
  on every 30 fps tick. **Progress 2026-06-19:** `MainWindow` now caches
  `project_end_time` and invalidates it on document edits/project load, so
  playback/seek/export no longer recompute the timeline end each tick. Remaining
  **Correctness fix 2026-06-21:** the monotonic 33 ms clock now remains the
  authoritative playhead clock during video playback; sparse frame timestamps
  from variable-frame-rate screen recordings no longer pause and jump the
  timeline. Remaining low-priority mitigation: reduce annotation repaint work
  when its visible state has not changed. Do not throttle playhead refreshes by
  decoded-frame changes; static VFR sections still need smooth playhead motion.
  **Fixed 2026-06-27:** the timeline/playhead still refreshes on every monotonic
  clock tick, but the canvas now requests a repaint only when its time-dependent
  state changes (annotation visibility/tracked-mask frame, slide, caption cue,
  or fade opacity). A deterministic 10 s synthetic sample required 1 canvas
  repaint request across 300 ticks instead of 300; focused tests cover static overlay
  intervals, visibility boundaries, and continuous fades.
- [x] **A clip that never reaches `LoadedMedia` left `_pending_seek_ms` stuck
  (correctness/robustness).** Fixed 2026-06-22: `_media_status_changed()` now
  clears `_pending_seek_ms` and `_pending_play` on terminal `NoMedia` or
  `InvalidMedia` status, releasing the timeline clock instead of permanently
  freezing playback. Focused regressions cover both terminal statuses while the
  existing test keeps deferred seeks pending through recoverable loading states.
- [x] **Overlay slides froze the underlying video preview.** Fixed 2026-06-22:
  playback sync and timeline ticks now treat only full-frame slides as blocking.
  Overlay slides render above a video while its `QMediaPlayer` continues, with
  focused regressions covering playback started within and continuing through
  an overlay.
- [x] **Multi-file Finder drop did N blocking imports + N preview reloads + N
  undo steps (perf/UX).** Fixed 2026-06-23: `dropEvent` now imports the accepted
  paths as one batch, selects the last successful import, then performs one
  preview load and one dirty/history operation for the gesture. Synchronous
  video probing remains unchanged and is a separate measurement-first follow-up.
  **Verified 2026-06-24:** the batch helpers (`_add_video_clip`/`_add_image_clip`,
  `ui/main_window.py:2646`/`:2656`) only mutate the model; the single trailing
  `_mark_dirty()` (`:2690`) is the lone history/dirty op for the gesture. No
  regression — the batching claim holds.
- [x] **Batch media import lacked feedback while probing videos synchronously
  (perf/UX).** `_import_media_files` (`ui/main_window.py:2671`) loops over
  the dropped paths calling `_add_video_clip` (`:2646`), which runs
  `probe_video` (`video_probe.py:6`) — a blocking `cv2.VideoCapture` open +
  metadata read — inline on the main thread with no progress feedback. Dropping
  many videos freezes the UI for the sum of all probe times. This is the
  measurement-first follow-up flagged when §40 batched the history/preview ops.
  **Mitigated 2026-06-24:** smoothness-fixture measurements were 3.3 ms median
  for 1080p and 9.9 ms for 4K, with an 85.8 ms cold outlier, so worker-thread
  lifecycle complexity was not justified. Multi-video imports now show
  determinate per-video metadata progress and yield to Qt between probes, while
  diagnostics records PHI-safe `media_probe` timings for real-world codecs and
  storage. Clip order and the single-history-step semantics from §40 remain
  covered by focused tests.
- [x] **§42's probe-progress dialog only reached drag-and-drop; the two
  explicit "Import Video" entry points still froze the UI (perf/UX +
  redundancy).** `_import_video` (`ui/main_window.py:2614`) is wired to both
  File → Import Video (`:1405`) and the Media Explorer "Import Videos" button
  (`:1872`), and it duplicates the `_import_media_files` loop inline — looping
  `_add_video_clip` → `probe_video` synchronously with no `QProgressDialog`.
  Only the drop handler (`:2738`) and single-file import (`:2670`) route through
  `_import_media_files` (`:2672`), so selecting many videos from the menu or the
  Media Explorer button still blocks the main thread for the sum of all probe
  times with zero feedback — the exact freeze §42 fixed for drops. `_import_image`
  (`:2630`) duplicates the same loop. Fix: have `_import_video`/`_import_image`
  delegate to `_import_media_files([Path(p) for p in paths])` after their
  file-dialog selection, deleting the duplicated loop/active-clip/dirty tail.
  **Fixed 2026-06-25:** `_import_video` and `_import_image` now delegate selected
  paths to `_import_media_files`, so File → Import Video and the Media Explorer
  multi-import buttons share the same progress dialog, active-clip selection,
  preview load, and single dirty/history operation as drag-and-drop. Focused
  regressions cover both dialog entry points.

### New findings — 2026-11-12 full-sweep automation run

- [x] **2026-11-12 app review: 21 tickets, NE-010 to NE-030.** Five P1
  (redaction coverage after timeline edits, head-trim ripple, export overlay
  coordinates, cross-volume export, PHI review reset by view actions). Details,
  evidence, and acceptance criteria live in
  [CODING_TICKETS.md](CODING_TICKETS.md); report in
  [desktop/docs/review-2026-11-12/REVIEW.md](desktop/docs/review-2026-11-12/REVIEW.md).
  Not duplicated here. **Shipped:** NE-010 (redaction coverage across timeline
  edits) and NE-011 (head-trim ripple independent of drag path) shipped in
  v0.5.15-alpha (`e1b0839`). NE-012–NE-031 shipped in v0.5.17-alpha
  (`2343eb6`, 2026-11-16) after multi-agent correctness review and the NE-026
  export-decode / static-composition benchmarks; macOS CI passed 696 tests.
  The remaining open work is hardware/real-media/Windows/installer-smoke
  **validation** (tracked in CODING_TICKETS.md), not source code. During the
  November 15 release refresh, NE-010/NE-011 were marked software verified after
  live confirmation that the tagged CI passed its tests and published all
  installers.

- [x] **`AudioPreview.sync` stats every narration file on disk ~30×/sec during
  playback (perf; blocks the UI thread on external/iCloud media).**
  `ui/audio_preview.py:30-41` rebuilds its `active` set on every call, and the
  comprehension evaluates `Path(track.path).exists()` for each positive-duration,
  positive-volume audio track. `sync` is called from `_tick_timeline_playback`
  (`ui/main_window.py:2296`) on the 33 ms timeline clock, so each active
  narration path is `stat`-ed ~30 times per second on the main thread. On local
  SSD this is cheap, but NeuroEdit deliberately supports keep-in-place external
  and iCloud-backed media (Link Video Folder), where `stat` latency is a
  documented pain point — re-checking existence per tick can stutter the exact
  smooth-playhead motion the VFR/monotonic clock work protects. A file's
  existence does not change within a playback session: check it once when the
  player entry is created (the missing-file case can reuse the existing
  `failed`/teardown path) rather than on every tick. Affected:
  `ui/audio_preview.py`. Fixed 2026-11-16: a one-second existence cache avoids
  per-tick filesystem calls, while seek/source changes recheck immediately.

### New findings — 2026-11-13 incremental run (ripple overlay fix `e1b0839`)

- [x] **Trim-drag rewind runs twice per mouse move (redundant work).**
  In `TimelineCanvas.mouseMoveEvent` the trim-handle branch calls
  `self._rewind_trim_drag(clip)` (`ui/editor_panels.py:819`) immediately before
  `_apply_trim_start` / `_apply_trim_end`, and each of those methods rewinds
  again at its top (`ui/editor_panels.py:1226` and `:1247`). Those two apply
  methods have no other callers, so during every trim drag
  `restore_timeline_positions` — which iterates all clips, slides, audio tracks,
  transcript segments, markers, and annotations — runs twice per mouse move
  instead of once. Drop the explicit call at `:819` (the apply methods already
  self-rewind) to halve the per-move restore cost. Low risk, low-to-moderate
  payoff (only during an active drag, small n today). Affected:
  `ui/editor_panels.py`. **Resolved by the precise-trim rewrite (NeuroEdit 1.3.0
  alpha 2, `ad121b5`).** `_rewind_trim_drag` is gone; `mouseMoveEvent`'s
  trim branch now captures `_trim_drag_origin = (clip, positions)` once at press
  and calls `restore_timeline_positions(positions)` exactly once per move
  (`ui/editor_panels.py:1181-1189`) before the rewritten `_apply_trim_start` /
  `_apply_trim_end`, which no longer self-rewind — they set the new trim and
  `ripple_after` the changed span. Restore now runs once per move. Verified
  2026-12-14. Benchmark: median trim-move CPU with 720 extra markers fell
  3.684→2.085 ms (HANDOFF 2026-12-12).

- [x] **Clip reorder re-places only redactions, not other annotations/markers
  (possible functionality gap — confirm intent).** `_commit_clip_move`
  (`ui/editor_panels.py:871`) calls `move_redactions_with_clips`, which moves
  only `type == "redact"` annotations to follow their footage after a reorder.
  Non-redact annotations (rectangle, arrow, brush, label) and markers keep their
  absolute timeline time, so after clips are reordered they point at whatever
  footage now sits at that time rather than the footage they were drawn on —
  the same class of mis-alignment NE-010 fixed for redactions, but for visual
  callouts and chapter markers. This may be intentional scope (NE-010 was
  redaction-specific and privacy-critical), so this is a decision, not a
  confirmed bug: either extend reorder re-placement to all annotation types +
  markers, or document the limitation alongside the existing "Known trade-offs"
  note in HANDOFF. Affected: `models.py` (`move_redactions_with_clips`),
  `ui/editor_panels.py` (`_commit_clip_move`). **Resolved by the storyline-move
  rewrite (see HANDOFF 2026-11-20).** `_commit_clip_move`
  now calls `ProjectState.reorder_storyline`, which moves everything *connected*
  to each shifted clip — markers, finite labels (+ mask frames), cover/overlay
  slides, loose captions, and audio lying inside the clip — by that clip's shift
  via `connected_to_span`. The "extend re-placement" option was chosen; whole-
  timeline labels and multi-item narration intentionally stay put, and redactions
  still route through `move_redactions_with_clips`.

- [x] Fixed 2026-12-26. Skip sorting when no redactions exist.
  **`move_redactions_with_clips` sorts clip spans even when the project has
  no redactions (minor, one-shot).** The method builds and sorts `moves` before
  it can short-circuit, and `_commit_clip_move` always constructs `old_spans`
  for every clip. When `self.annotations` contains no `type == "redact"` entry
  there is nothing to move; an early return (or skipping `old_spans`
  construction) when no redaction exists avoids the work. Runs only on a reorder
  commit, not per tick, so payoff is small — fold into the fix for the item
  above if that work happens. Affected: `models.py`, `ui/editor_panels.py`.

### 2026-11-17 incremental run (`e1b0839..947503b`, NE-012–NE-031 wave)

No new optimization findings. The large diff (74 files, +10.6k/-3.0k) is the
NE-012–NE-031 ticket wave shipped in v0.5.17-alpha (`2343eb6`): export overlay
transform, cross-volume export, bundled/PATH ffmpeg resolution, autosave
preservation, upright-still decoder, SAM cache management, read-only tutorial
tour, caption PHI gate, and the slider/text undo-coalescing (`ui/edit_gesture.py`
+ `HistoryMixin._flush_pending_edits`). The perf-sensitive paths were already
measured and optimized by that work — export CFR decode reads frames forward
(`_frame_for_clip` `read_forward` / `cap.grab()`) instead of re-seeking, so the
NE-026 benchmark's seek-per-frame cost only applies to true VFR sources; the
static-composition benchmark did not justify a new cache. The three 2026-11-13
items above remain open (the ticket wave touched `editor_panels.py` /
`models.py` for other reasons but did not address the double-rewind, the
reorder-replacement scope question, or the no-redaction early return).

### 2026-11-18 incremental run (`947503b..7a2fb21`, v0.5.18–v0.5.22 waves + working tree)

Reviewed the MPG working-copy import (v0.5.18), in-app updater (v0.5.19),
inserted slides (v0.5.20), translocated-app update fix (v0.5.21), instant cuts
(v0.5.22), and the uncommitted working-tree change adding timeline filmstrip
thumbnails + scrub throttling. Most of this code was multi-agent reviewed and
self-benchmarked per the release records; the findings below are the residual
items.

- [x] **Filmstrip key tuples are rebuilt on every playhead repaint (per-tick
  allocation on the hot path).** `TimelineCanvas._paint_filmstrip`
  (`ui/editor_panels.py`) runs whenever the paint rect intersects the filmstrip
  band. During playback `RichTimelineWidget.refresh_playhead` invalidates a
  16px **full-height** strip (`canvas.update(x-7, 0, 16, height)`), which always
  intersects that band, so `_paint_filmstrip` fires each tick and rebuilds the
  `videos` / `redactions` / `covers` comprehension tuples (O(clips+annotations+
  slides)) just to compute `key` and compare it to `_filmstrip_key` — then skips
  the re-layout because the key is unchanged. The static-cache design
  deliberately keeps playhead-only repaints to a cheap blit; this reintroduces
  per-tick allocation. Fix: skip the key rebuild when the repaint rect is the
  narrow playhead strip and `_filmstrip_key` is already set, or memoize the
  project-derived tuples on a document fingerprint like `_static_fingerprint`.
  Low risk; payoff grows with clip/annotation count. Affected:
  `ui/editor_panels.py`. **Resolved by the timeline visible-region cache
  (NeuroEdit 1.3.0 alpha 1, `82717b3`).** `_filmstrip_key` is now
  `(viewport, self._static_cache_key)` (`ui/editor_panels.py:793`), and the
  `videos` / `redactions` / `covers` comprehensions are built **inside** the
  `if self._static_cache_key is None or key != self._filmstrip_key:` block
  (`:794-808`), so a playhead-only repaint (unchanged viewport + fingerprint)
  compares the cheap key and skips the rebuild entirely. The document-derived
  tuples are no longer allocated per tick. Verified 2026-12-14.

- [x] **Playback tick now performs ~6 linear clip/slide scans per frame.**
  `_tick_timeline_playback` (`ui/main_window.py:2555`) already calls
  `_clip_at_time` / `_slide_at_time` four times (active, active_slide,
  next_active, next_slide); the v0.5.22 cue path adds `_maybe_cue_next_clip` →
  `_next_cut_clip` → another `_clip_at_time` (plus the next-cut lookup) every
  tick. CLAUDE.md already rules the per-tick `_clip_at_time` scan an accepted
  O(n) cost for small n, so this is a low-priority consolidation, not a bug:
  if projects grow, compute the active clip/slide once per tick and thread the
  result (and `now`) into `_next_cut_clip` instead of re-scanning. Watch item;
  only act if a large-project profile shows it. Affected: `ui/main_window.py`.
  **Resolved by binary-search clip lookup (NeuroEdit 1.3.0 alpha 2, `ad121b5`).**
  `ProjectState.clip_at_time` (`models.py:391`) now uses `bisect_right` on
  `clips` keyed by `start_time` when the storyline is ordered. `prepare_playback`
  (`models.py:381`) checks the order once per edit (set at tick top,
  `ui/main_window.py:3149`) and `invalidate_playback` clears it on any edit
  (`models.py:388`), so every per-tick `_clip_at_time` is O(log n); the
  overlapping/unordered fallback keeps first-listed precedence. `_slide_at_time`
  stays a linear scan (tiny n, accepted per CLAUDE.md). Benchmark: steady
  playback tick 1.016→0.223 ms, pre-cut tick 1.191→0.230 ms with 720 cuts/1,200
  labels/40 slides (HANDOFF 2026-12-12). Verified 2026-12-14.

### 2026-11-19 incremental run (`7a2fb21..f9bbffe`, v0.5.23–1.1 waves)

Reviewed the v0.5.23→1.1 waves: live scrub previews + label fitting (NE-033/034),
clip speed effects (NE-035/036), style refresh + wheel guard (NE-037–040), the
Save As rebuild (`project_copy.py`), and the export overhaul (`export_plan.py`,
rebuilt `exporter.py`, one-sheet `ui/dialogs.py`). New files `scrub_preview.py`
(single-worker latest-request decoder — clean), `wheel_guard.py`, and
`project_copy.py` (worker-thread copy — clean) had no findings. The chevron-SVG
writer (`ui/styles.py:_chevron_icon`) is `path.exists()`-guarded, so theme
switches don't rewrite it — not a finding. Clip-speed mapping
(`VideoClip.effective_speed`/`source_time_at`/`timeline_time_at`) is a couple of
comparisons per call — negligible. The five items above (2026-11-13, 2026-11-18)
remain open; this wave rewrote `editor_panels.py`/`main_window.py` for other
reasons but did not address the double trim-rewind, the reorder-replacement scope
question, the no-redaction early return, the filmstrip key rebuild, or the
per-tick scan consolidation.

- [x] Fixed 2026-12-26. Preview and export each reuse up to 128 font measurements.
  **Annotation label fit layout is recomputed on every paint/export frame
  (NE-033, new this wave).** `annotation_label_layout` (`annotation_label.py:27`)
  runs a font-fitting pass — `QFontMetricsF.boundingRect` measurements plus a
  binary search over pixel sizes for oversized text — on every call, but its
  result depends only on the annotation's `label`/`font_size`/`show_label`/
  `geometry` and the source `width`/`height`, all constant across the frames of a
  clip. `paint_annotation_label` calls it per rendered frame in the exporter
  (`exporter.py:1433`, `_paint_annotations` → `paint_annotation_label`, once per
  visible labeled annotation per frame) and per playback tick in the live canvas
  (`ui/canvas.py:276`); a selected text annotation also recomputes it 2–3×
  within a single paint (paint at `:276`, then `selection_bounds` at `:339` and
  `attached_label_rect` at `:483`). (Line numbers re-confirmed 2026-12-14 at
  `bff04c0`; the 1.3.0 wave did not memoize `annotation_label_layout`, so this
  stands.) The pre-NE-033 inline label draw did not bisect, so the
  per-frame cost grew with the shared fitter. Measured p95 stayed inside the
  10 ms frame budget (HANDOFF 2026-11-18, "every frame through the Python label
  renderer" → 11.2 ms), so this is low priority, but the work is redundant: cache
  the frozen `LabelLayout` keyed by `(ann.id, label, font_size, show_label,
  geometry-tuple, width, height)` so a static label lays out once per clip instead
  of per frame. Affected: `annotation_label.py`, `exporter.py`, `ui/canvas.py`.

- [x] **Static mask PNGs are re-decoded from disk on every export frame
  (pre-existing; surfaced reviewing the rewritten `exporter.py`).** In
  `_paint_annotations` (`exporter.py:1348`) a `mask`/`tracked-mask` annotation
  does `QImage(mask_path)` per rendered frame. For a static `mask`,
  `Annotation.mask_path_at` (`models.py`) always returns the same `mask_path`, and
  for a `tracked-mask` it returns the current keyframe's path, which is constant
  between sparse keyframes — so the identical PNG is read and decoded from disk on
  every frame of the masked segment (e.g. ~1800 re-decodes over a 60 s clip at
  30 fps). This block predates the review window (unchanged since the June 6
  initial commit `85e6498`), so it is not a regression and was not touched by the
  export rewrite, but it is genuine redundant per-frame I/O in the export hot
  path and has no recorded intentional-skip rationale. Fix: memoize the decoded
  mask `QImage` by path (a small last-N cache) in the exporter. Low-to-moderate
  priority; export is encoder-bound (~190 fps VideoToolbox) so the payoff shows
  only on mask-heavy exports. Affected: `exporter.py`. **Resolved by the export
  image-cache rebuild (NeuroEdit 1.3.0 alpha 1, `82717b3`).** Mask decode now
  routes through `ExportEngine._read_overlay_image` (`exporter.py:1229`, called
  at `:1408`), which keeps an LRU `_qt_image_cache` (shares the 32 MiB /
  `_IMAGE_CACHE_ITEMS` bound with the still cache), so a static `mask` or a
  tracked-mask keyframe PNG is decoded once per path and reused across frames.
  The cache is cleared on teardown (`:466`). Measured: 12 full-HD stills retained
  29.7 MiB at peak (down from 71.2 MiB), revisited frames byte-identical (HANDOFF
  2026-12-11). Verified 2026-12-14.

### 2026-11-21 incremental run (working tree: storyline moves + import placement)

`HEAD` is still `f9bbffe` (no new commits), but the working tree now carries the
storyline-move and import-placement rewrite documented in HANDOFF 2026-11-20
(`models.py` +278, `ui/editor_panels.py`, `ui/main_window.py`), which the prior
no-op run had not deep-dived. Reviewed the new model helpers (`storyline_order`,
`storyline_slides`, `_reserved_gaps`, `storyline_insert_index`,
`connected_to_span`, `storyline_move_preview`, `_plan_storyline_move`,
`reorder_storyline`, `_carry_riders`, `make_clip`/`make_image_clip`/
`insert_clips_at`) and their drag-preview/import callers. This rewrite resolved
the 2026-11-13 reorder-replacement item above. The import path
(`insert_clips_at`, `_timeline_time_at_drop`, `_finish_media_import`) runs once
per import — not a hot path, no findings. One perf finding on the drag hot path:

- [x] Fixed 2026-12-26. Calculate the storyline once and defer nonvisual tracks until drop.
  **(Measured 2026-12-23: under 1 ms at normal size, 67–69 ms per move only when
  dragging the first of 300 clips to the end. Low priority.)**
  **Clip-reorder preview recomputes the storyline (`_reserved_gaps` →
  `storyline_slides` → `storyline_order`) O(n) times per drag mouse-move.**
  `TimelineCanvas._preview_clip_move` (`ui/editor_panels.py:1181`) fires from
  `mouseMoveEvent` on every pointer move during a clip drag and calls
  `storyline_insert_index` *and* `storyline_move_preview`. Each independently
  rebuilds `storyline_order()` (→ `storyline_slides()` → `_reserved_gaps()`,
  which sorts all clips, sorts all full-frame slides, and runs a nested
  gap-coverage loop), so the ordering is computed at least twice per move. Worse,
  inside `_plan_storyline_move` every shifted item's `connected_to_span` call
  recomputes `anchored = {id(s) for s in self.storyline_slides()}`
  (`models.py:645`), i.e. `_reserved_gaps` runs once more per shifted item — and
  a full reorder shifts ~n items, so `_reserved_gaps` runs ≈ `2 + n` times per
  mouse-move: O(n²·log n) per preview, continuously during the drag. The set of
  storyline slides / reserved gaps is constant for the duration of one preview.
  Fix: compute `storyline_order()` / the storyline-slide id set once per
  `_preview_clip_move` (or per `_plan_storyline_move`) and thread it into
  `storyline_insert_index` and `connected_to_span` instead of recomputing.
  Low risk, active-drag-only; small n today (a few dozen clips), so low-to-
  moderate priority — same class as the open filmstrip-key-rebuild and
  double-trim-rewind items. Affected: `models.py`, `ui/editor_panels.py`.

### 2026-11-22 incremental run (`f9bbffe..HEAD` = `09a2972`, combined-controls layout + timer teardown)

The storyline/import rewrite reviewed on 2026-11-21 (working tree) is now
committed verbatim in this range, so it was not re-reviewed. The genuinely new
code is the **combined playback/timeline controls layout** and the **timer
teardown** (`a40e4ca`, `7447149`, `b8bc574`) in `RichTimelineWidget`
(`ui/editor_panels.py`): the shared toolbar scroll area (`setWidgetResizable`
+ dynamic fixed height), the new `_update_height_limit` (splitter-aware pane
fit, replacing the fixed 300 px `_timeline_scroll_height`), and a coalescing
single-shot `_height_timer` parented to the widget that replaced the per-signal
`QTimer.singleShot(0, ...)`. Reviewed for hot-path cost: `_update_height_limit`
runs on `refresh()` and debounced on scrollbar `rangeChanged`; the per-frame
playback path uses `refresh_playhead` and only calls the full `refresh()` on a
clip/duration transition (`main_window.py:_refresh_timeline_playhead`), so it is
cold-path, not per-tick. The coalescing timer is itself the perf win (bursts of
`rangeChanged` collapse to one relayout; parented timer is cancelled on delete).
**No new findings.** The seven open items above remain open and unaddressed by
this range (it touched only storyline + layout code).

### 2026-12-02 incremental run (`09a2972..HEAD` = `2517394`, label resizing + deferred startup media check NE-041/042)

Two real code commits since last review (`bdf9727` release, `2517394`
publication record). The genuinely new code is **annotation-label resizing**
(`ui/canvas.py`, `annotation_label.py`) and the **deferred restored-media check**
(`ui/main_window.py`, `__main__.py`, `ui/update_workflow.py`).

- **Label resizing — reviewed clean, no finding.** The new `label_width`
  geometry, `label_handle_points`, the `hit_test_handle` nearest-handle `min()`,
  and `_resize_annotation_label` all run only in the Select drag gesture
  (`_select_press`/`_select_drag`) or when drawing the already-selected label's
  handles — user-driven, not a per-tick playback or export path. `annotation_label_layout`
  gains one `label_width` clamp but is still called once per gesture there; it is
  **not** memoized, so the open per-frame label-fit item below (annotation label
  fit recomputed every paint/export frame) is unchanged and still stands.
- **Startup media check — one low-priority finding (below).** Moving validation
  off the UI thread is the right call (window show 1,453→215 ms; first preview
  1,411→375 ms per the handoff bench) and the preview source is correctly probed
  first. The remaining cost is that the background scan probes serially.

- [x] Fixed 2026-12-26. Check the preview first, then up to three sources at once.
  **Restored-media startup scan probes every source serially on one thread.**
  `MainWindow._start_restored_media_check` (`ui/main_window.py:2675`; `scan()` at
  `:2700`) runs on a single daemon thread that loops the unique sources and calls
  the per-source `check(clip)` one at a time; for video sources that is a blocking
  `probe_video` ffmpeg subprocess each. The preview source is prioritized first
  (good — that is what unblocks the first frame), but the full "unavailable media"
  report only appears after the serial sum of all probes (~N × per-probe; the
  handoff measured ~150 ms each, so ~1.2 s for 8 sources). A bounded thread pool
  (preview first, then the rest concurrently) would surface missing/unreadable
  media sooner, matching the parallel-hydration pattern already used for iCloud
  dataless files (CLAUDE.md venv note, 32-thread pool). Low priority: it is
  already off the UI thread and the first preview is unaffected; the win is only
  the latency of the completeness report, and probe results are cached by file
  signature so a given source is probed once. Affected: `ui/main_window.py`.

### 2026-12-14 incremental run (`2517394..bff04c0` = NeuroEdit 1.3.0 alpha 1 + alpha 2)

First real-change run since 2026-12-02 (the 2026-12-03→12-11 runs were all no-op).
Four source commits shipped the 1.3.0 alpha 1/alpha 2 waves (`82717b3`, `ad121b5`
plus two `[skip ci]` publication records): 22 source files, +1,807/-876. Deep-dived
the perf-relevant changes — binary-search clip lookup + playback tick, the precise
trim-to-playhead rewrite, the timeline visible-region cache + filmstrip, the rebuilt
export image cache, the new shared `video_probe.py` / `FrameReader`, the background
autosave writer (`ui/history.py`), and the new `ui/export_review.py` review player.
This wave was multi-agent reviewed and benchmarked per HANDOFF (2026-12-11/12), and
the hot paths were re-verified clean here.

**Four open items resolved by this wave** (checked off above): the double trim-drag
rewind (precise-trim rewrite), the per-tick filmstrip key rebuild (visible-region
cache), the ~6 per-tick linear clip scans (binary-search `clip_at_time`), and the
per-export-frame static-mask re-decode (export image-cache `_read_overlay_image`).

**Four items still open and unaddressed by this range:** the no-redaction
`move_redactions_with_clips` sort (`models.py:580` — still builds+sorts `moves`
before the all-zero-shift short-circuit, no "no redaction annotations" early return),
the per-frame `annotation_label_layout` recompute (still not memoized; line refs
refreshed above), the O(n²·log n) clip-reorder storyline preview (`_preview_clip_move`
still calls `storyline_insert_index` + `storyline_move_preview`, each rebuilding
`storyline_order()`, and `connected_to_span` still recomputes `anchored` per shifted
item at `models.py:687`), and the serial restored-media startup scan (line refs
refreshed above).

**No new findings.** The genuinely new code is either carefully optimized
(binary-search lookup, `FrameReader` CFR grab-forward + VFR PTS bracketing shared by
preview/scrub/thumbnail/export, LRU image caches, background autosave writer) or
cold-path/user-driven (`export_review.py`, `project_store.py` asset-root handling,
`tutorial.py`, `labels_panel.py`, `audio_panel.py`). Scrub/thumbnail decoders use the
cheap metadata-only `VideoProbe.from_capture` and reuse one `FrameReader` per source,
so the ffmpeg-spawning `probe_video` stays off the per-frame paths. The per-tick
`_static_fingerprint` rebuild is the accepted §44/§45 repaint design (benchmarked
0.16 ms playhead repaint with 720 cuts/1,200 annotations/40 slides) — do not re-flag.

## P0 — Unblock and ship the current alpha

- [x] Fix the dev environment — Python 3.13 reinstalled 2026-06-10; venv
  revived in place, full suite runs.
- [x] Run `ruff check src tests` and `python -m pytest tests/ -q` — green and
  kept green through P1–P4.
- [x] Commit the working-tree changes — landed across the v0.3.x commits.
- [ ] Verify the generated macOS DMG launches, imports media, plays/scrubs, and
  exports an MP4 plus `.export-report.txt`.
- [ ] Decide when to make the GitHub repository private (recommended —
  commercialization intent; see HANDOFF). **Owner action.**
- [ ] Decide when to add Windows Authenticode signing and macOS Developer ID
  signing/notarization. **Owner action.**

## P1 — Timeline editing gaps — ✅ SHIPPED 2026-06-10

All five items implemented (selection outlines, marker edit/delete, clip
rename, zoom-to-fit with Shift+Z toggle-back, snapping with Shift-bypass and
magnet toggle); see Completed section. Follow-ups deliberately deferred:
marker dragging, multi-select, keyboard-delete of timeline selection,
snap-indicator guide line.

## P2 — SAM and mask workflow — ✅ SHIPPED 2026-06-10

All six items implemented (named mask list, delete + orphan cleanup, re-track,
persisted status row, missing-backend explainer, propagation window,
per-mask palette colors); see Completed section. Follow-ups since completed:
single-frame segmentation now stamps `sam_last_run`, mask-list rows are disabled
while a SAM job is running, the inline missing-backend explainer is the single
setup entry point instead of competing with an auto-opened setup dialog, and
track-window UI preferences persist across SAM panel instances via `QSettings`.
No open P2 implementation follow-up is currently code-ready.

## P3 — Privacy and PHI review — ✅ SHIPPED 2026-06-10

All five items implemented (guided PHI review mode, pre-export attestation
checklist with flags written to the export report, `audio_reviewed_for_phi`
flag + Audio-panel checkbox + warn-not-block on export-with-audio, Reveal
MP4/Report buttons, configurable storage location with first-run prompt
recommending a non-cloud-synced folder); see Completed section. Follow-ups
since completed: per-stop review progress persists so a paused guided review can
resume after reopening, and storage-root changes offer a copy-only migration of
existing autosave data. No open P3 implementation follow-up is currently
code-ready.

## P4 — Captions, transcript, and export polish — ✅ SHIPPED 2026-06-10

All items implemented except Intel Mac evaluation (captions from transcript,
canvas preview, simple export-safe style controls, SRT + WebVTT export,
export history, collapsible Advanced export group, per-tag QA checklist
template); see Completed section.

- [ ] Evaluate Intel Mac build support if testers need it.

## Quality and regression coverage (continuous — pair with each phase)

- [x] Regression tests for the 2026-06-09 review bugs (audio-track delete,
  Cut media_type/fades, exporter duration, from_dict tolerance) —
  `tests/test_regressions.py`.
- [x] Headless `MainWindow()` construction + 5-panel switch test —
  `tests/test_main_window_headless.py`.
- [x] Autosave restore and new-project tests.
- [x] Exporter tests: defaults produce no audio stream; export report
  contains the PHI/consent flag block.
- [x] Resize test at 1085×600 / 1280×720 / 1920×1080 asserting no horizontal
  scrollbar on the right panel (found and fixed a real bug: the panel
  minimum width ignored the vertical scrollbar + frame, so every panel
  scrolled sideways by ~20 px whenever the vertical scrollbar was visible).
- [ ] Keep `ruff check src tests scripts` and `python -m pytest tests/ -q` green
  before every release tag.

## P4.5 — Code health and runtime cost (engineering; no new features)

Highest-leverage engineering work while P0 release items stay owner/hardware
blocked and P5 stays parked. All items are measurement-first and
behavior-preserving — the 170-test suite and `ruff` must stay green with no
user-visible change. Full rationale and acceptance criteria in
[NEXT_OPTIMIZATION_PLAN.md](NEXT_OPTIMIZATION_PLAN.md) Phase 6.

**Optimization sweep 2026-06-16:** with Phases 1–5 (brand system, smoothness
caching, workflow refinement) shipped, this section is now the active work
front. Verified the three open items still stand against the current tree:
`ui/main_window.py` was 6,114 lines with 17 classes still co-located; the undo
path still double-serializes per tick (see below); and cold-start import
deferral is unaudited. No new test regressions. Recommended order is unchanged:
modularize first (makes the rest safer to review), then undo cost, then the
import audit.

- [x] Modularize `ui/main_window.py` by responsibility — the
  graphics view + annotation item and the SAM worker QObjects are already
  extracted (see Progress below), and the app dialogs now live in `ui/dialogs.py`;
  the `MainWindow` class has since been split into cohesive workflow mixins.
  Mechanical moves only; no logic changes. Target met: no `ui/` module is over
  ~2,500 lines. **Progress
  2026-06-14:**
  Project Library dialog + thumbnail worker extracted to `ui/project_library.py`
  and re-exported from `main_window`. **Progress 2026-06-16:** canvas graphics
  moved to `ui/canvas.py`, SAM worker QObjects moved to `ui/sam_workers.py`, and
  both are re-exported from `main_window`. **Progress 2026-06-17:** SAM setup,
  storage location, PHI review, export checklist, export, and export history
  dialogs moved to `ui/dialogs.py` and are re-exported from `main_window`.
  **Progress 2026-07-03:** `ExportWorker` moved to `ui/export_worker.py` and is
  re-exported from `main_window`; its on-demand exporter import is unchanged.
  **Progress 2026-07-04:** `SamPanel` moved to `ui/sam_panel.py` and is
  re-exported from `main_window`, preserving the existing public import and SAM
  workflow behavior.
  **Progress 2026-07-05:** `LabelsPanel` and its preset persistence moved to
  `ui/labels_panel.py`; `main_window` re-exports the panel and shares the preset
  definitions without changing label editing behavior.
  **Progress 2026-07-06:** removed the unused legacy `TimelineWidget` after a
  repository-wide reference check confirmed that `RichTimelineWidget` is the
  only live timeline implementation.
  **Progress 2026-07-07:** moved the header/About brand identity helpers to
  `ui/branding.py`; `main_window` imports the shared SVG mark renderer and
  wordmark font helper, preserving existing compatibility imports.
  **Progress 2026-07-08:** moved pure `MainWindow` utility constants/helpers
  to `ui/main_window_utils.py`; `main_window` re-exports the mask palette,
  media extension sets, formatting/color helpers, SAM propagation-window math,
  and orphan-mask cleanup helpers for compatibility.
  **Progress 2026-07-09:** moved the SAM workflow orchestration methods to
  `ui/sam_workflow.py` as a mixin; `MainWindow` keeps the same signal wiring
  and SAM behavior while the segmentation/propagation/download controller logic
  is isolated from the rest of the window class.
  **Progress 2026-07-10:** moved the MP4/caption export controller methods to
  `ui/export_workflow.py` as a mixin; `MainWindow` keeps the same export button,
  menu action, progress dialog, history, reveal, and report behavior. This brings
  `main_window.py` below the ~2,500-line target. **Progress 2026-08-16:**
  moved undo/redo dirty-state and autosave controller methods to
  `ui/history.py` as a mixin, preserving snapshot semantics and autosave reuse
  while leaving project actions in `main_window.py`. Current line counts:
  `main_window.py` ~2,384, `history.py` ~204, `export_workflow.py` ~312,
  `sam_workflow.py` ~565,
  `main_window_utils.py` ~68, `branding.py` ~74, `labels_panel.py` ~525,
  `sam_panel.py` ~412, `dialogs.py` ~804, `canvas.py` ~1,285,
  `sam_workers.py` ~146. **Completed 2026-08-17:** current line-count review
  confirms no `ui/` module is over the ~2,500-line target. Remaining
  modularization is lower priority and should only target cohesive slices that
  simplify future work.
- [x] Modularize `ui/editor_panels.py` (~2,960 lines) — it is also over the
  ~2,500-line `ui/` target. Extract `AudioPanel` (~970 lines, the largest
  class) into its own `ui/audio_panel.py`, re-exported from `editor_panels`;
  that alone brings the file under ~2,000 lines. Mechanical move only.
  **Done 2026-06-15:** `AudioPanel` moved to `ui/audio_panel.py`, shared
  timeline helpers moved to `ui/timeline_utils.py`, `editor_panels.py` now
  re-exports `AudioPanel` and is ~2,245 lines.
- [ ] Reduce undo/redo snapshot cost: every dirty tick still calls full
  `ProjectState.to_dict()` *and then* a second full `json.dumps` (for the BLAKE2
  hash) *before* the dedup decides to discard the snapshot, so mask-heavy or
  long-transcript projects pay two O(project size) serializes per edit even when
  nothing changed. Autosave (`store.save`, every 2 s when dirty) then serializes
  the same `ProjectState` a third time, independently. Evaluate a cheaper
  change-check ahead of the full serialize, a single shared per-dirty-tick
  serialization reused by both the history hash and autosave, compact JSON
  storage, and a cumulative-size cap (in addition to the 50-entry count); measure
  snapshot time + resident memory on the smoothness fixture before/after. Keep
  undo semantics identical. **Progress 2026-06-14:** dedup now uses compact
  BLAKE2 hashes; pre-serialize short-circuit, shared serialization, compact
  storage, cumulative-size cap, and the memory measurement are still open.
  **Progress 2026-06-18:** history pushes now reuse the same `ProjectState.to_dict()`
  result for the next autosave when no later UI-only/direct dirty change invalidates
  it; focused tests cover reuse and invalidation. Pre-serialize short-circuit,
  compact storage, cumulative-size cap, and smoothness-fixture memory measurement
  remain open. **Progress 2026-07-01:** history now tracks each snapshot's compact
  JSON byte size and evicts the oldest undo states above a 64 MiB cumulative cap,
  while always retaining the current state. **Progress 2026-07-02:** the stacks
  now retain those compact JSON bytes instead of duplicate nested dictionaries.
  On 50 smoothness-fixture edits, traced retained memory fell from 0.631 MiB to
  0.400 MiB (36.6%) while median push time stayed flat (0.640 ms to 0.629 ms).
  **Progress 2026-07-11:** a cached no-op history push now compares the current
  project dict against the cached autosave dict and returns before the compact
  JSON/hash pass, preserving redo clearing and autosave reuse. A true
  pre-`to_dict()` short-circuit remains deferred unless the model gains a safe
  document revision signal; do not add broad mutation bookkeeping for this
  micro-optimization. On 2026-12-26, caching field names and copying project data
  directly reduced the median history push for a large case from 11.15 to 8.52 ms.
  Unchanged pushes fell from 6.38 to 3.75 ms. The model still has no revision signal.
- [x] Audit cold-start import cost — completed 2026-06-29. The export pipeline
  is now imported only when export, still capture, or export-settings creation
  is requested; `torch` remains lazy. Live-caption helpers remain eager because
  the normal canvas preview uses them. Warm `main_window` import stayed flat at
  a 0.17 s median while removing the exporter from the startup module graph.
- [x] Housekeeping: remove the iCloud conflict copies under `src/`
  (`__init__ 2.py`, `__main__ 2.py`, `video_probe 2.py`, `ui/__init__ 2.py`) —
  already `.gitignore`d but physically present and confusing to tooling.

## P5 — Stryker Imaging / Video Integration (parked: needs sample data)

These items target compatibility with Stryker's surgical imaging stack
(1688 AIM 4K, SDC4K / SDC3, SPY-PHI, Connected OR Hub, Studio3). There is
no public Stryker SDK; integration is via DICOM, FTP/SMB drop zones, and
shared file formats. **Before building any of this, acquire sample SDC4K /
Connected OR Hub output files** — banner positions, filename conventions, and
bundle formats below are all assumptions until verified against real captures.

### Ingest from Stryker hardware

- [ ] Read DICOM-encapsulated video (Video Endoscopic Image Storage SOP and
  Secondary Capture Multiframe) so files exported from PACS or written by the
  Connected OR Hub can be imported directly without conversion.
- [ ] Auto-populate project metadata (patient ID, study date, procedure, surgeon)
  from the DICOM header on import — gated by an explicit "import PHI" confirmation.
- [ ] Recognize Stryker SDC filename / folder conventions on import and pre-fill
  the project name and tags.
- [ ] Detect 4K vs 1080p source resolution on import and default the export preset
  accordingly.

### Multi-stream / fluorescence workflows

- [ ] Synchronized multi-stream timeline: when an AIM / SPY-PHI case has parallel
  white-light + ICG fluorescence recordings, show them as stacked tracks with a
  locked playhead and let the user pick which stream is primary per timeline segment.
- [ ] Fluorescence-aware annotation preset: a "Fluorescence finding" label group
  with high-contrast colors that read against the green ICG overlay or the
  grayscale NIR background.
- [ ] Picture-in-picture / side-by-side export composer for white-light +
  fluorescence views in a single output MP4 (common in case-review decks).
- [ ] Import AIM mode-change markers if the SDC writes a sidecar log listing
  imaging-mode timestamps; surface them as timeline chapters automatically.

### PHI handling for Stryker output

- [ ] One-click "Redact Stryker patient banner" preset that covers the fixed
  top-left/right banner region the Connected OR Hub burns into recorded video.
  Verify position against several SDC4K sample files before shipping defaults.
- [ ] Patient-ID consistency check: when multiple media files are added to a
  project, compare DICOM Patient ID tags and warn if they differ.

### DICOM export (compatible with Stryker's PACS path)

- [ ] Export the edited MP4 as a DICOM Video Endoscopic Image Storage SOP
  instance, preserving the original Study / Series / Patient identifiers, so
  the redacted edit can be pushed back into the same PACS study.
- [ ] Emit a DICOM Structured Report (SR) sidecar containing the annotation list
  (label, timestamp range, observer, free text) so PACS viewers can render
  observations alongside the video.
- [ ] Optionally emit annotations as a DICOM Greyscale Softcopy Presentation State
  (GSPS) object so PACS can overlay them on the original pixels without baking
  them into the encoded stream.

### Hospital workflow integration

- [ ] Modality Worklist (MWL) client: query a configured DICOM MWL endpoint to
  pull the day's scheduled cases and pre-create projects with surgeon, procedure,
  and scheduled time pre-filled.
- [ ] Configurable "publish to" destination — FTP, SMB share, or DICOM Store SCU
  — mirroring the targets the Connected OR Hub already writes to.
- [ ] HL7 FHIR `Media` resource export (for sites with FHIR EMRs) so the finished
  edit can be referenced from the patient's chart.

### Studio3 / MyPatient Hub interop

- [ ] Read Studio3 case bundles (the archive format MyPatient Hub downloads) and
  import them as NeuroEdit projects. Depends on documenting the bundle structure
  from sample files — lower priority until sample data is available.

### Acceptance

A surgical-case clip captured on a Stryker 1688 / SDC4K can be imported into
NeuroEdit, redacted (banner + annotations), and exported back to PACS as a DICOM
Video instance plus a Structured Report — without leaving the app or touching
command-line tools.

## Completed (kept for context; details in HANDOFF.md)

- [x] Project Library: duration + media count per row, thumbnails, missing-media
  indicator, relative timestamps, Reveal in Finder/Explorer, status colors.
- [x] Annotation workflow: duplicate at playhead (Cmd+D), Delete button in the
  inspector + Delete/Backspace on canvas, custom label presets persisted to
  `~/.neuroedit/custom_label_presets.json`, set start/end to playhead.
- [x] 2026-06-09 review: transcript-deletion bug, Cut losing media_type/fades,
  export duration ratchet, ffmpeg pipe deadlocks, Windows thumbnail/date bugs,
  SAM3 frame-loading speedup + 4K downscale, mask-cache memory cap, undo-history
  noise from draw settings, forward-compatible project loading, HF token
  masking, env-aware weight-cache path.
- [x] P1 timeline editing (2026-06-10): FCP-style selection outline
  (`#FFD60A` + brightness lift) on clips/audio/slides/markers; marker
  context-menu + double-click edit and delete (≥12px hit area); clip rename
  via context menu; zoom-to-fit ("Fit" button + Shift+Z, second press restores
  prior zoom/scroll); snapping to playhead/edges/markers/t=0 with 10-screen-px
  threshold, Shift momentary bypass, magnet toggle (default on). Playhead
  scrubbing never snaps. 13 new tests in `tests/test_timeline_editing.py`.
- [x] P3 privacy/PHI review (2026-06-10): guided PHI review stepper (Edit
  menu) over clips/slides/audio with what-to-look-for hints — completing it
  sets `phi_review_confirmed`; per-stop progress persists for paused/resumed
  review sessions; single pre-export attestation checklist
  (PHI/de-id/consent required, audio warn-only) pre-filled from project state,
  flags written to the export report; `audio_reviewed_for_phi` flag +
  Audio-panel checkbox + preflight warning; Reveal MP4/Reveal Report on the
  completion dialog; configurable storage root (`storage/projectRoot` in
  QSettings) with first-run prompt recommending non-cloud-synced folders and a
  copy-only migration flow for existing autosave contents. UX grounded in
  clinical-software research (soft stops over hard stops, alert-fatigue
  avoidance, human-in-the-loop review). Focused tests in
  `tests/test_phi_review.py`.
- [x] P4 captions + export polish (2026-06-10): `captions.py` turns transcript
  segments into accessibility-conventional cues (≤42 chars/line, ≤2 lines,
  proportional split timing, speaker prefixes) with SRT/WebVTT export and a
  shared canvas/exporter painter (white-on-dark box, safe-area margins);
  caption style fields + Audio-panel controls + live preview; burn-in export
  option that forces re-render over cue spans; File → Export Captions and
  Export History (QSettings, Reveal buttons); collapsible Advanced export
  group (CRF/fps/size/AAC bitrate) glued to presets; per-tag QA checklist
  template. 11 tests in `tests/test_captions.py`.
- [x] P2 SAM mask workflow (2026-06-10): 3D-Slicer-style mask list in the SAM
  panel (color swatch, inline rename, visibility checkbox, context menu);
  delete routes through undo-safe `_delete_annotation`, orphan mask PNGs swept
  at app close (undo/redo stacks respected); explicit Re-track replays stored
  `prompt_points` and replaces frames in place; propagation and single-frame
  segmentation both persist `sam_last_run` in the project and show it as a
  status row; missing-backend explainer with Install/Download buttons is the
  setup entry point; track window spinbox + "To clip end" default; 8-color mask
  palette (no red) burned into the saved PNGs. Focused tests in
  `tests/test_sam_workflow.py`. UX choices grounded in research on
  Premiere/Resolve/FCP/Roto Brush/3D Slicer conventions and complaints.
