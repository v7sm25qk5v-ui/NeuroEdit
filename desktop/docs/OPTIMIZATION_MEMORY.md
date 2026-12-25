# Optimization review memory

Moved unchanged from `desktop/CLAUDE.md`. Read this before an optimization or performance review,
and record "Last reviewed", findings and known false positives here, not in `CLAUDE.md`.
Where older notes in `HANDOFF.md` say "CLAUDE.md memory", they mean this file.

## Optimization Automation Memory

- **Last implementation:** 2026-11-16 (v0.5.17-alpha) — export per-frame decode
  (`exporter._frame_for_clip`) reads CFR frames forward instead of re-seeking,
  and `AudioPreview.sync` caches narration-file existence for one second instead
  of `stat`-ing every track per playback tick.
- **Last reviewed:** 2026-12-14 (HEAD `bff04c0`). Incremental run over
  `2517394..bff04c0`, the **NeuroEdit 1.3.0 alpha 1 + alpha 2** waves (`82717b3`,
  `ad121b5`, plus two `[skip ci]` publication records): 22 source files,
  +1,807/-876. First real-change run since 2026-12-02 (2026-12-03→12-11 were all
  no-op). Deep-dived the perf-relevant changes; the wave was already multi-agent
  reviewed and benchmarked (HANDOFF 2026-12-11/12). **Four prior open items
  resolved** (checked off in TODO): (1) double trim-drag rewind — the precise-trim
  rewrite dropped `_rewind_trim_drag` and restores positions once per move then
  `ripple_after`s; (2) per-tick filmstrip key rebuild — `_filmstrip_key` is now
  `(viewport, _static_cache_key)` and the `videos`/`redactions`/`covers` tuples are
  built only inside the key-changed branch; (3) ~6 per-tick linear clip scans —
  `clip_at_time` now `bisect_right`es an ordered storyline (`prepare_playback`/
  `invalidate_playback` gate the `_ordered_playback` flag), tick 1.016→0.223 ms;
  (4) per-export-frame static-mask re-decode — mask decode routes through the LRU
  `ExportEngine._read_overlay_image`. **Four items still open** (untouched by this
  range): the no-redaction `move_redactions_with_clips` sort, the per-frame
  `annotation_label_layout` recompute (still unmemoized), the O(n²·log n)
  clip-reorder storyline preview, and the serial restored-media startup scan.
  **No new findings** — the new code is either carefully optimized or cold-path.
  Line refs for the two moved open items refreshed in TODO. Four open now.
- **Prior reviewed:** 2026-11-22 (HEAD `09a2972`). Incremental run over
  `f9bbffe..HEAD` (the 1.2 / 1.2.1 release waves). The storyline-move +
  import-placement rewrite is now committed verbatim from the working tree the
  2026-11-21 pass already deep-dived, so it was not re-reviewed; its one open
  finding (clip-reorder preview recomputes the storyline O(n) times per drag)
  stands. The genuinely new code is the **combined playback/timeline controls
  layout** + **timer teardown** in `RichTimelineWidget` (`ui/editor_panels.py`,
  commits `a40e4ca`/`7447149`/`b8bc574`): shared toolbar scroll area, new
  splitter-aware `_update_height_limit` (replaced fixed-300 px
  `_timeline_scroll_height`), and a coalescing widget-parented `_height_timer`
  that replaced per-signal `QTimer.singleShot(0, _update_height_limit)`.
  Reviewed-clean: cold-path (runs on `refresh()` / debounced scrollbar
  `rangeChanged`, not per playback tick — `_refresh_timeline_playhead` uses
  `refresh_playhead` for playhead-only moves and only full-`refresh()` on a
  clip/duration transition), senior-reviewed, and the coalescing timer is itself
  the perf win. **No new findings.** The seven open items (double trim-rewind,
  no-redaction early return, filmstrip key rebuild, per-tick scan consolidation,
  annotation-label fit, static-mask re-decode, clip-reorder preview) stay open;
  this range touched only storyline + layout code. Earlier passes below stand.
  **Re-checked 2026-11-23, 2026-11-24, 2026-11-25, 2026-11-26, 2026-11-27,
  2026-11-28, 2026-11-29, 2026-11-30, and again 2026-12-01** — `09a2972` is still
  HEAD, `git log 09a2972..HEAD` is empty and no source files changed (only the
  prior runs' still-uncommitted markdown edits), so all nine were no-op incremental
  runs with nothing new to analyze; the seven open items stand.
- **Prior reviewed:** 2026-11-21 (HEAD still `f9bbffe`); `f9bbffe..HEAD` was
  empty, but the working tree carried the storyline-move + import-placement
  rewrite (`models.py` +278, `ui/editor_panels.py`, `ui/main_window.py`)
  documented in HANDOFF 2026-11-20, which the 2026-11-20 no-op run had not yet
  deep-dived. Reviewed those new model helpers and their drag-preview/import
  callers. Outcome: the 2026-11-13 reorder-replacement item was **resolved** by
  the rewrite (`reorder_storyline`/`connected_to_span` move connected markers,
  finite labels, slides and short audio with each clip); one new low-to-moderate
  finding filed (TODO "2026-11-21 incremental run") — `_preview_clip_move`
  recomputes `_reserved_gaps`/`storyline_slides`/`storyline_order` ≈ `2+n` times
  per drag mouse-move (O(n²·log n) per preview). Import placement
  (`insert_clips_at`, `_timeline_time_at_drop`) is once-per-import, not a hot
  path — no finding.
- **Prior reviewed:** 2026-11-19 (HEAD `f9bbffe`); re-checked 2026-11-20 — no new
  commits since (`f9bbffe..HEAD` empty), so no-op incremental run, nothing to
  analyze. The 2026-11-19 pass below still stands. Incremental run over
  `7a2fb21..f9bbffe`, the v0.5.23→1.1 waves (36 source files changed in the
  range, +3.4k/-1.1k over `src/`). New files reviewed: `annotation_label.py`
  (shared label fit/paint, NE-033), `ui/scrub_preview.py` (NE-034 single-worker
  latest-request decoder — clean), `project_copy.py` (Save As worker-thread
  copy — clean), `ui/wheel_guard.py` (NE-040), `export_plan.py` (presets/bitrate/
  estimate/`automatic_fps`). Rewritten: `exporter.py` (+813, one-pass join+mix,
  `-progress pipe:1`, cancel-kill, pre-encode checks, `sweep_stale_export_temp`),
  `ui/dialogs.py` (one export sheet). Two low-priority findings filed (see TODO
  "2026-11-19 incremental run"): the NE-033 label fitter reruns its bisection
  layout per export frame / preview tick though the result is constant per
  annotation+source size; and `_paint_annotations` re-decodes a static mask PNG
  from disk every export frame (pre-existing, June-6 code, not a regression). The
  five earlier open items (2026-11-13, 2026-11-18) stay open — this wave rewrote
  `editor_panels.py`/`main_window.py` for other reasons but did not address them.
- **Prior reviewed (2026-11-18, `7a2fb21`):** incremental run over
  `947503b..7a2fb21` (v0.5.18–v0.5.22 waves + uncommitted working tree): 46
  committed files +5.7k/-182, plus the working-tree filmstrip-thumbnail /
  scrub-throttle change. Deep-dived the perf-relevant new code: timeline
  filmstrip (`ui/timeline_thumbnails.py`, off-thread LRU thumbnail decode) and
  its paint integration (`_paint_filmstrip` / `_layout_filmstrip`), the instant-
  cuts cue player (`_maybe_cue_next_clip` / `_next_cut_clip` / `_take_cue`), and
  the inserted-slide model helpers (`insert_gap`, `slide_insert_point`,
  `move/place/resize_inserted_slide`, `move_redactions_with_clips`). Two low-
  priority findings filed (see TODO "2026-11-18 incremental run"): per-tick
  rebuild of the filmstrip key tuples on the playhead-only repaint, and the
  playback tick now doing ~6 linear clip/slide scans per frame via the cue path.
  The updater modules (`update_*.py`, `ui/update_*.py`) and `media_convert.py`
  are user-driven (network/import), not paint/playback paths — no findings. The
  three 2026-11-13 items stay open (the waves touched `editor_panels.py` /
  `models.py` but did not address them; `move_redactions_with_clips` gained an
  all-zero-shift early return but still builds+sorts `moves` before checking for
  any redaction, so item 340 stands).
- **Prior reviewed (2026-11-17, `947503b`):** incremental run over
  `e1b0839..947503b`, the NE-012–NE-031 ticket wave shipped in v0.5.17-alpha
  (`2343eb6`): 74 files, +10.6k/-3.0k. Deep-dived the perf-relevant changes
  (`exporter.py` overlay transform + cross-volume publish + ffmpeg resolution,
  new `ui/edit_gesture.py`, `HistoryMixin._flush_pending_edits`, `_frame_for_clip`
  decode path). No new findings: the wave was already multi-agent reviewed for
  correctness and self-benchmarked (NE-026 export decode / static composition).
  The three 2026-11-13 items stay open (the diff touched `editor_panels.py` /
  `models.py` but did not address them). The `AudioPreview.sync` per-tick `stat`
  item was already fixed 2026-11-16.
- **Prior incremental review (2026-11-15, `e1b0839`, unchanged):** second
  consecutive empty-diff run; no new findings; four open items carried forward.
- **Prior incremental review (2026-11-14, `e1b0839`):** incremental run with an
  empty code diff — no new commits and no manual code edits since the 2026-11-13
  review. No new findings; the four open items re-confirmed and carried forward.
- **Prior incremental review (2026-11-13, `e1b0839`):** incremental run over
  `3e00fc0..HEAD` (single commit: v0.5.15-alpha ripple overlay fix NE-010/NE-011).
  Deep-dived the new `models.py` redaction-ripple helpers (`_ripple_redaction`,
  `move_redactions_with_clips`, `timeline_positions` / `restore_timeline_positions`,
  `_shift_mask_frames`) and the `editor_panels.py` trim-drag rewind path. Three
  findings filed (see TODO "2026-11-13 incremental run"): double rewind per trim
  mouse-move (`_rewind_trim_drag` called both in `mouseMoveEvent` and inside the
  apply methods); reorder re-places only redactions, not other annotations/markers
  (possible gap — confirm intent); and a minor one-shot sort in
  `move_redactions_with_clips` when no redactions exist.
- **Prior full-sweep (2026-11-12, `3e00fc0`):** deep-dived `fdce351..HEAD`
  (v0.5.6→v0.5.14: timeline reorder/drag, labels-in-timeline, narration recording
  rewrite, background media-import probing, brush annotation, video-transition
  last-frame hold, keep-in-place external media). Filed the per-tick narration
  `stat` finding in `AudioPreview.sync` (fixed 2026-11-16: one-second cache,
  immediate checks on seek and source change). Phase 6 modularization
  remains complete; keep future splits ownership-driven rather than
  line-count-driven, and keep a true pre-`to_dict()` undo shortcut deferred
  unless the model gains a trustworthy document revision signal.
- **Mode:** incremental going forward. Next review should deep-dive files changed
  after `bff04c0` plus one hop. (Full-sweep baselines: `22085f9` 2026-06-17 and
  `3e00fc0` 2026-11-12.)
- **Out-of-scope paths:** `desktop/dist/` and any build output; `*.lock`;
  `.venv/` (symlinked into iCloud, see venv note); vendored deps; iCloud
  conflict copies (`* 2.py`, `.gitignore`d).
- **Known false positives / intentionally not optimized:**
  - `ui/styles.py:_chevron_icon` (NE-038) writes stepper/combo chevron SVGs to a
    temp dir for QSS `image: url(...)`, but is guarded by `path.exists()` and
    named by colour, so each icon is written once; theme switches re-run
    `_build_stylesheet` but skip the writes. Not per-tick, not a finding — skip.
  - `project_copy.py` and `ui/scrub_preview.py` are correct-by-design (worker
    thread + local event loop; single-worker latest-request decoder). Reviewed
    2026-11-19 with no findings — don't re-flag unless their logic changes.
  - Storyline-move + import-placement rewrite (working tree, HANDOFF 2026-11-20)
    reviewed 2026-11-21. The import path (`make_clip`/`make_image_clip`/
    `insert_clips_at`, `_timeline_time_at_drop`, `_finish_media_import`) is
    once-per-import, not a paint/playback path — no finding. The only drag-path
    cost is the per-mouse-move storyline recompute (open TODO 2026-11-21); the
    rest of `reorder_storyline`/`connected_to_span`/`_carry_riders` is
    correct-by-design. Don't re-review this rewrite from scratch when it commits
    unless its logic changes — just confirm the one open finding.
  - `VideoClip.effective_speed` (`models.py`) runs an isinstance + two bound
    comparisons per call and is hit several times per playback tick / export
    frame, but the cost is negligible vs. decode/paint — not worth memoizing.
  - `AnnotationGraphicsItem.paint` (`ui/canvas.py:86+`) allocates
    `QColor`/`QPen`/`QBrush`/`QFont` from string literals per paint — idiomatic
    Qt; the overlay only repaints on annotation change or playback tick, so
    caching pens is a micro-optimization with marginal payoff. Skip.
  - `_clip_at_time` / `_slide_at_time` linear scans per playback tick are O(n)
    but n is small (a few dozen clips); not worth an index until projects grow.
  - Historical per-session test counts in HANDOFF (§ entries) are left as
    written by prior sweeps — do not "correct" 117/118 there.
  - `ui/dialogs.py` (`873b74d`) is a verbatim mechanical move of dialog code
    that was already reviewed in the `22085f9` full sweep — no new findings.
    Skip re-reviewing it unless its logic (not just its location) changes.
  - Identity rendering (`_render_svg_pixmap` / `_restyle_identity`, §37) re-rasterizes
    the mark SVG on theme toggle and on every About-dialog open. Both are rare,
    user-driven events (not a paint/playback path), so caching the pixmap by
    (theme, size, dpr) is a marginal win — skip, same rationale as the per-paint
    Qt allocations below.
  - §36 overlay-slide change adds no per-tick cost: `_tick_timeline_playback`
    computes `active_slide`/`next_slide` once and reuses them; net `_slide_at_time`
    calls per tick are unchanged (still ~2). Don't re-flag it as new scan cost.
  - §35 invalid-media recovery handles terminal `NoMedia`/`InvalidMedia` status in
    `_media_status_changed`. Qt6 sets that status on load failure (alongside
    `errorOccurred`), so the status handler covers the unloadable-clip case; a
    separate `errorOccurred` slot would be redundant — not a gap.
  - Autosave snapshot reuse (`6700b67`) was audited for the stale-snapshot risk:
    all five `self.dirty = True` sites live in `main_window.py` and each either
    refreshes `_autosave_snapshot` (the history push) or nulls it; no other
    module sets `dirty` directly (panels route through `_mark_dirty`). The
    shallow-copy snapshot shares nested dicts with the cached autosave dict, but
    neither is mutated in place, so the aliasing is safe. No correctness issue,
    no new finding — don't re-audit unless a new `dirty` write path is added.
  - `TimelineCanvas.paintEvent` (`ui/editor_panels.py:445`) caches the static
    layer in a QPixmap keyed by `(bounds, _static_fingerprint(zoom))`, which
    deliberately omits `current_time`; per-tick playback only repaints the
    playhead + snap indicator over the cached pixmap. The NeuroEdit 1.3.0
    visible-region cache bounds the cached pixmap to the visible viewport
    (`STATIC_CACHE_MAX_PIXELS`) and `_static_fingerprint` builds the project-tuple
    key each paint, but the benchmark measured the whole playhead repaint at
    0.16 ms with 720 cuts / 1,200 annotations / 40 slides — so the per-tick
    fingerprint build is proven cheap. `_annotation_lanes`, `_slide_lanes`, and
    `_slide_lane_count` are memoized on geometry signatures. `set_project` keeps
    the pixmap when the project object is unchanged, so anything new drawn on the
    static layer must also be added to `_static_fingerprint`. This is the §44/§45
    repaint-reduction work — do not re-flag timeline paint (or the per-tick
    `_static_fingerprint` rebuild) as per-tick scan cost.
  - `VideoGraphicsView._video_frame_changed` (`ui/canvas.py`) copies each decoded
    frame into `_last_video_frame`, but `QVideoFrame` is implicitly shared
    (ref-counted); rasterization to a QPixmap happens only in
    `begin_video_transition` (a source cut), never per frame. Not a per-frame
    cost — skip.
  - `project_end_time()` is called O(annotations) per *static* timeline render,
    but that render only runs on edits (cache miss), and `_tick_timeline_playback`
    uses the cached `MainWindow._project_end_time()`. Playback is unaffected; not
    worth threading a cache through `TimelineCanvas`.
  - `ui/timeline_thumbnails.py` (`TimelineThumbnails`) decodes filmstrip frames
    off the GUI thread on a single low-priority `QThreadPool` (named
    `timelineThumbnailPool`), batches `_BATCH_SIZE=4` per 30 ms cycle, caches
    `QImage`s in an LRU (`_CACHE_SIZE=192`) with a 45 s expiry, and caps the
    visible strip at `MAX_VISIBLE_THUMBNAILS=96`. Decode is correct-by-design
    (null-frame and broken-media paths leave the plain clip bar; cancelled
    batches let the visible strip retry). Do not re-flag the decode/cache as a
    perf issue — the only residual cost is the per-paint key rebuild in
    `_paint_filmstrip` (open TODO 2026-11-18), not the worker.
  - `_paint_filmstrip` redacted-source protection: `_layout_filmstrip` drops
    thumbnails for any video whose source is covered by a redaction (by
    normcase+abspath path, so other splits of that source are protected too) and
    for tiles under a non-overlay, non-inserted cover slide, so raw PHI frames
    can never surface in the strip. Keep this filter if the filmstrip layout is
    touched. `test_timeline_thumbnails.py` locks it.
  - Export per-frame decode (`exporter._frame_for_clip`) already avoids the
    NE-026 benchmark's seek-per-frame cost for constant-frame-rate sources: it
    trusts OpenCV's CFR index and reads frames forward (`read_forward` /
    `cap.grab()` for a 0–2 frame skip) rather than re-seeking each frame, falling
    back to timestamp seek only for true VFR files or large jumps. The
    `benchmark_export_decode.py` 5× seek-vs-sequential gap is the worst-case VFR
    cost, not the common path — do not re-flag export decode as a caching/seek
    optimization. (NE-026 also measured static composition and chose no new cache.)
  - Annotation-label resizing (NeuroEdit 1.2.2, NE-041, `ui/canvas.py` +
    `annotation_label.py`): the `label_width` geometry, `label_handle_points`,
    the nearest-handle `min()` in `hit_test_handle`, and `_resize_annotation_label`
    all run only in the Select drag gesture or when painting an already-selected
    label's handles — user-driven, not a per-tick/export path. Reviewed clean
    2026-12-02. Don't re-flag as paint cost. (It did not memoize
    `annotation_label_layout`, so the open per-frame label-fit item is unaffected.)
  - `media_convert.py` (MPG→MP4 working-copy transcode) and the updater modules
    (`update_release.py`, `update_service.py`, `update_install.py`,
    `ui/update_dialog.py`, `ui/update_workflow.py`) are user-driven import/network
    paths, not paint/playback hot paths. Transcode is a one-time per-file ffmpeg
    pass at import; the updater has no startup network check. No per-tick cost —
    out of scope for playback/paint optimization unless their logic changes.
- **Architecture notes (high-signal):**
  - Ordered-playback clip lookup (NeuroEdit 1.3.0, `models.py`):
    `ProjectState.clip_at_time` `bisect_right`es `clips` by `start_time` when
    `_ordered_playback` is True (half-open intervals; incoming clip owns a cut),
    else falls back to a first-listed linear scan for overlapping/unordered
    projects. `prepare_playback()` computes the flag once (called at the tick top,
    `main_window._tick_timeline_playback`) and `invalidate_playback()` clears it on
    any edit; the exporter sets it for a render and clears it after. `_slide_at_time`
    stays linear (tiny n). This is why the per-tick scan item is closed.
  - Shared source timing (NeuroEdit 1.3.0, `video_probe.py`): `probe_video(path)`
    returns a frozen `VideoProbe` (frame_count/width/height/fps, optional
    `video_end`); for irregular/VFR fps it reads the tail PTS via a bounded
    `_packet_end` ffmpeg `framecrc` pass (`-sseof -0.5`, `-frames:v 512`, no decode)
    — import/relink/export-plan only, never per-frame. `FrameReader` does the
    per-frame decode: a CFR fast path (`cap.grab()` grab-forward for short advances,
    skips colour conversion) that falls back to observed-PTS bracketing when a
    POS_MSEC seek drifts. Preview (`ui/scrub_preview.py`), filmstrip
    (`ui/timeline_thumbnails.py`), SAM (`sam_backend.py`) and export (`exporter.py`)
    all reuse one `FrameReader` + the cheap `VideoProbe.from_capture` per source —
    don't re-flag their decode as a probe cost.
  - Export image caches (NeuroEdit 1.3.0, `exporter.py`): `_image_cache` (still
    RGB buffers) and `_qt_image_cache` (overlay/mask `QImage`s) are LRUs sharing a
    32 MiB / `_IMAGE_CACHE_ITEMS` bound each, keyed by path, cleared on teardown.
    One picture over that budget (a 12 MP photo) is kept beside the smaller ones.
    `_read_overlay_image` serves overlay-image and mask decodes from `_qt_image_cache`;
    `_video_states[path]` holds one `FrameReader` per source. This closed the
    per-frame mask-decode item.
  - Precise trims (NeuroEdit 1.3.0, `ui/editor_panels.py`): the trim-drag branch of
    `mouseMoveEvent` stashes `_trim_drag_origin = (clip, positions)` at press and on
    each move calls `restore_timeline_positions(positions)` once, then
    `_apply_trim_start`/`_apply_trim_end`, which set the new trim and `ripple_after`
    the changed span (no self-rewind). `_rewind_trim_drag` is gone. Bracket keys and
    the clip menu also trim to the playhead; Escape restores the pre-drag trim.
  - Background autosave writer (NeuroEdit 1.3.0, `ui/history.py`): autosave encodes
    (`_snapshot_payload`) and writes on a `max_workers=1` `ThreadPoolExecutor`
    (`_autosave_writer`), guarded by `_autosave_revision` and flushed before any
    document-replacing action. `_autosave_snapshot` still caches the pushed
    `to_dict()` for the no-op short-circuit. The open "pre-`to_dict()` short-circuit"
    item is unchanged.
  - Export review player (NeuroEdit 1.3.0, `ui/export_review.py`): `ExportReviewDialog`
    plays the finished MP4 in a standalone `QMediaPlayer`/`QVideoWidget`, independent
    of the editable timeline; opened from the export toast or history. Guided PHI
    review runs beside the preview and returns to skipped sections. Cold/user-driven.
  - Clip speed (v0.5.25, NE-035/036, `models.py`): `VideoClip.speed` is source
    seconds per timeline second (0.25×–4×, `CLIP_SPEEDS`). `effective_speed` /
    `source_time_at` / `timeline_time_at` / `duration` map through it; trims and
    split bounds stay in source seconds and everything else (preview, scrub,
    filmstrip, SAM, exporter, timed redactions) maps through the rate. A project
    with any non-1× clip writes schema 2 (`_schema_version`); normal-speed
    projects stay schema 1. Export renders the edited rate regardless of the
    transport speed; source audio uses pitch-preserving tempo filters.
  - Label fitting (v0.5.24, NE-033, `annotation_label.py`): `annotation_label_layout`
    is the single source of truth for label box/text geometry, shared by live
    canvas (`ui/canvas.py`) and exporter (`exporter.py`). It fits the label in
    source pixels — one centered measure, then word-wrap, then wrap-anywhere, then
    a binary search over pixel size for oversized text — and returns a frozen
    `LabelLayout`. Keep canvas/export paint in parity through this one function.
    (Open TODO 2026-11-19: it is recomputed per frame though the result is static.)
  - Live scrub preview (v0.5.24, NE-034, `ui/scrub_preview.py`): `ScrubDecoder`
    keeps one `max_workers=1` executor for the duration of a playhead drag and
    replaces pending work as the pointer moves (latest-request wins). The
    `ScrubTarget.clip_key` carries the clip mapping so a late frame from another
    split/source/edit can't be painted under this clip's overlays; forward seeks
    within 400 ms reuse the decoder, larger/backward jumps use the keyframe index.
    Filmstrip decoding pauses during the drag; the exact release seek uses the
    native player.
  - Save As copy (NeuroEdit 1.0, `project_copy.py`): plan (dedupe by destination,
    skip up-to-date), free-space check (same-volume APFS clones not counted), then
    a copy that clones on APFS or else copies in 8 MB chunks, copying mode+times
    only (not `st_flags`, which fails on iCloud dataless files) and supporting
    cancel. Runs on a worker thread behind an app-modal `QProgressDialog`
    (`_run_save_copy` spins a local `QEventLoop`); `project.json` is written only
    after every copy succeeds; cancel/error removes only files the save created.
  - Wheel guard (NE-040, `ui/wheel_guard.py`): installed app-wide in
    `__main__.main()`. Spin/combo/sliders (not scrollbars) take the wheel only
    when focused, else the event bubbles to the parent so the panel scrolls; their
    focus policy becomes `StrongFocus` on polish so the wheel can't focus them.
  - Narration recording (v0.5.14, `ui/audio_panel.py`) now waits for
    `QMediaRecorder` `StoppedState` before probing the *recorded file's* real
    duration (`_probe_audio_duration`, wav-header or ffmpeg), instead of using
    monotonic elapsed; it handles recorder errors, project-change-mid-recording,
    and zero/non-finite durations. `recording_pending` blocks app close.
    Zero-duration audio tracks are now valid placeholders (duration input min is
    0.0), consistent with the "ignore inactive audio" export/preflight rules.
  - Narration *preview* during playback lives in `ui/audio_preview.py`
    (`AudioPreview`): per-track `QMediaPlayer`+`QAudioOutput`, synced from
    `_tick_timeline_playback`. Players are created/torn down as tracks enter/leave
    the active window; `QAudioOutput` volume is clamped 0..1 (export can amplify
    to 2). File existence checks use a one-second cache during continuous playback
    and refresh immediately on seek or source change.
  - Audio import duration probing runs in a single Python executor worker; a GUI
    timer commits the result only for the original, unchanged document. Cancel
    discards results; an already running probe finishes before its Python thread
    exits. Window teardown stops polling, so late results cannot mutate a closed
    project. The insertion time is captured before probing.
  - Media import probing runs off-thread: `MediaImportWorker`
    (`ui/media_import_worker.py`) on a `QThread`, probing each path and
    re-stat-ing before/after to discard metadata if the file changed mid-probe.
    Thread lifecycle (started→run, finished→quit/deleteLater) is wired in
    `main_window._import_media_files`.
  - Deferred restored-media check (NeuroEdit 1.2.2, NE-042, `main_window._start_restored_media_check`):
    `MainWindow(defer_media=True)` and `resume_after_update(..., defer_media=True)`
    skip the synchronous `_validate_loaded_project_media` on the construction/
    reopen path; `__main__.main()` calls `_start_restored_media_check` *after*
    `window.show()`. A single daemon thread probes the unique `(media_type, path)`
    sources (preview source first via dict re-insertion), putting
    `(source, file_signature, problem)` onto a `SimpleQueue`; a 30 ms `QTimer`
    (`_startup_media_timer`, parented) polls, restores the playhead frame as soon
    as the preview result lands (only if not playing/scrubbing), caches each
    problem by `(source, *signature)` in `_media_problem_cache`/`_media_stat_cache`,
    and calls `_report_loaded_project_media` once all sources are checked.
    `_clip_media_problem` is now a `@staticmethod` and uses `QImage` (not
    `QPixmap`, which needs the GUI thread) for image probes so it is thread-safe.
    A `threading.Event` (`_startup_media_cancel`) + the project/store identity
    check in `poll()` abort the scan when the project is replaced or the window
    closes. Open TODO 2026-12-02: the scan probes serially — a bounded pool would
    report completeness sooner.
  - Redaction ripple (v0.5.15, NE-010/NE-011, `models.py`): on a ripple edit
    `ProjectState.ripple_after` routes `type == "redact"` annotations through
    `_ripple_redaction` (covered footage stays covered; a redaction grows over
    footage revealed at the edit point; a finite window never collapses to 0,
    which means "to end of timeline"). Clip reorder routes them through
    `move_redactions_with_clips`, which re-places each redaction to the smallest
    single window still holding all its covered footage (so a redaction spanning
    now-non-adjacent clips widens rather than exposing either piece). Trim drags
    snapshot the whole timeline at press via `timeline_positions()` and re-apply
    one ripple from that state per mouse move (`restore_timeline_positions` +
    `_rewind_trim_drag`), so the result is independent of the drag path; a trim
    drag dropped on the trash deletes the clip as it was at press. Non-redact
    annotations/markers are NOT re-placed on reorder — only on ripple trims via
    `ripple_after` — see the open TODO item questioning whether that is intended.
  - New `brush` freehand annotation type: stored as normalized `points` in
    `geometry`, painted as a round-cap/round-join polyline in both the live canvas
    (`ui/canvas.py:_paint_brush`) and the exporter (`exporter.py:_paint_brush`);
    hit-test is per-segment distance. Keep canvas/export paint in parity.
  - Undo/redo = full `ProjectState.to_dict()` JSON snapshots (cap 50 entries and
    64 MiB of compact serialized bytes), deduped
    by BLAKE2 hash. `_push_history()` builds `to_dict()` once and caches the full
    dict in `_autosave_snapshot`;
    autosave (2 s when dirty) reuses it via `ProjectStore.save_data(dict)` when
    still valid, so the third independent serialize is gone on the common
    push-then-autosave path. As of 2026-07-11, a cached no-op push also skips
    the compact JSON/hash pass when the current dict matches `_autosave_snapshot`.
    Compact byte storage, the 64 MiB cap, and fixture measurement are complete;
    only a true pre-`to_dict()` short-circuit remains open, and only if it can
    be proven without broad mutation bookkeeping.
  - Modularization is past the Phase 6 line-count target: `main_window.py`
    ~2,384 lines (down from ~6,500); canvas → `ui/canvas.py`, SAM workers →
    `ui/sam_workers.py`, SAM workflow → `ui/sam_workflow.py`, export workflow →
    `ui/export_workflow.py`, dialogs → `ui/dialogs.py`, export worker →
    `ui/export_worker.py`, branding → `ui/branding.py`, utility helpers →
    `ui/main_window_utils.py`, audio → `ui/audio_panel.py`, project library →
    `ui/project_library.py`, all re-exported from their origin module where
    compatibility requires it. `ui/history.py` owns dirty-state, autosave, and
    undo/redo snapshot controller methods. Future splits should be
    ownership-driven rather than line-count-driven.
  - Slider/text undo-coalescing (v0.5.17, `ui/edit_gesture.py`): `EditGesture`
    mirrors the canvas's `annotation_mutated`/`edit_committed` for panel widgets —
    live mutations emit `changed` (history-less dirty mark), and the gesture ends
    (idle timer, focus-out, or source switch) emits `committed` (one undo
    snapshot). `CommitTextEdit` adds the missing `editingFinished` to `QTextEdit`.
    `HistoryMixin._flush_pending_edits` runs before any document-replacing action
    (undo/redo/save/project-switch/close): it calls `interpretText()` on every
    spinbox in the audio/slides/labels panels (NE-016: `setKeyboardTracking(False)`
    means typed digits reach the model only on Enter/focus-out, which a menu
    shortcut triggers neither) and commits each panel's open gesture.
  - Playback-loop optimization is partially complete: `MainWindow._project_end_time()`
    caches `project_end_time()` for seek/playback/export and invalidates on
    document edits/project load/undo/redo restores. Playback uses the monotonic
    timeline clock rather than sparse media-position events so VFR recordings
    keep smooth playhead motion. Still open: measure and reduce redundant
    annotation repaint work; decoded-frame changes must not gate playhead refresh.
  - Project replacement now confirms unsaved edits, blocks only result-producing
    export/SAM jobs, clears media caches, and reseeds undo/redo history for the
    loaded document. Do not reintroduce a trailing dirty-mark on project open.
  - Deferred-seek state machine (§30b): a seek issued right after `setSource()`
    is silently dropped because the media isn't loaded, so a trimmed clip would
    play from 0 instead of `trim_start`. On a **fresh** source
    `_sync_player_to_timeline` stashes `_pending_seek_ms`/`_pending_play` and
    `pause()`s; `_media_status_changed` applies the seek (and plays if still in
    playback) once status is `LoadedMedia`/`BufferedMedia`. While
    `_pending_seek_ms` is outstanding both `_position_changed` and
    `_tick_timeline_playback` bail. Terminal `NoMedia`/`InvalidMedia` statuses
    clear the pending seek/play state so an unloadable source releases the
    timeline clock.
  - Finder drag-and-drop (§32) and file-dialog imports (§43):
    `MainWindow.setAcceptDrops(True)` +
    `dragEnterEvent`/`dropEvent`; `_dropped_media_paths` filters local files by
    `VIDEO_EXTENSIONS | IMAGE_EXTENSIONS`; each accepted path routes through the
    same `_import_media_files` helper as File -> Import Video, File -> Import
    Image, and single-file Media Explorer imports. **Placement (2026-11-20):**
    imports go in at the playhead (captured when the import starts) or, for a drop
    over the timeline, at the drop point — snapped to the nearest storyline edge
    (`slide_insert_point(..., boundaries_only=True)`, never splits a clip) and
    placed with `ProjectState.insert_clips_at`, which uses `insert_gap` so
    everything after moves later (an opening title at 0:00 stays first). The
    playhead moves to the first new clip, which becomes active; status "Added N
    clips at …". `add_clip`/`add_image_clip` still append for other callers.
    `tests/test_import_placement.py`. A batch import loads one preview and creates
    one dirty/history operation; multi-video batches also share the §42 metadata progress dialog.
  - Published baseline suite is **943 tests** (NeuroEdit 1.1 tagged-CI verified on
    2026-11-18: 943 macOS passes, both installers built; see HANDOFF). The 1.1
    export overhaul added 64 tests (`test_export_plan.py`,
    `test_export_engine_pipeline.py`, `test_export_sheet.py`). The gate is
    `ruff check src tests scripts` + `python -m pytest tests/ -q`, both green at
    the last release marker. The NE-012–NE-031 wave added the export,
    undo-coalescing, caption-PHI, tutorial-safety, lifecycle, and
    version-consistency suites. Informational Windows CI remains blocked by the
    `QSettings.fileName()` forward-slash vs backslash fixture assertion (NE-027
    follow-up); it does not gate releases.
  - torch/SAM stack is lazy by design (venv has no torch → SAM no-ops); the
    cold-start import audit is complete and keeps the exporter out of the normal
    startup module graph.
  - Identity assets (§37/§38): header + About lockups use theme-matched SVG marks
    (`neuroedit-mark-{light,dark}.svg`) rasterized at DPR via `_render_svg_pixmap`;
    `_restyle_identity` re-renders them on theme change. The wordmark font is the
    bundled Space Grotesk TTFs under `resources/fonts/`, loaded once (guarded by
    `_wordmark_fonts_loaded`) via `QFontDatabase.addApplicationFontFromData`;
    `_wordmark_font()` falls back to the app font if the family fails to register.
    Regenerate packaged icons with `scripts/generate_icons.py` from
    `resources/neuroedit-appicon.svg`.
