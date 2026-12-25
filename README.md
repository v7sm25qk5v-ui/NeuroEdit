# NeuroEdit

NeuroEdit is a standalone desktop video editor for preparing operative video for
conference, research, and educational use. Editing and export run locally;
NeuroEdit does not upload video or audio to a cloud editing service.

[NeuroEdit 1.3.0 alpha 4](https://github.com/v7sm25qk5v-ui/NeuroEdit/releases/tag/v1.3.0-alpha.4) · [Latest downloads](https://github.com/v7sm25qk5v-ui/NeuroEdit/releases/latest)

### What's new in 1.3.0 alpha 4

- **Export crash fixed.** NeuroEdit could crash or freeze as an export finished,
  was cancelled or ran out of disk space. Please update from alpha 2 or alpha 3.
- **Faster to open and edit.** In a simulated first launch after an update,
  the Mac window no longer freezes for several seconds. Slides with large
  photos, timeline thumbnails and labels respond sooner.
- **Faster exports with large photos.** A 10-second test case with two phone-size
  photos took 2.3 seconds instead of 11.

The retained security findings are tracked in [SECURITY_FIXES.md](SECURITY_FIXES.md).
The original scan had partial coverage; these fixes do not constitute a completed audit.

## Features

- **Timeline editing** — smooth variable-frame-rate playback, bounded Split
  Clip with ripple trim/delete, drag-to-reorder with snapping, fades, chapter
  markers, zoom-to-fit, and iMovie-familiar Command-B, Space, and frame-step
  shortcuts.
- **Annotation tools** — rectangle, ellipse, arrow, text, and freehand brush /
  highlight overlays over video or captured stills, with per-anatomy label
  presets and a duplicate-at-playhead shortcut.
- **SAM segmentation (source builds)** — click-to-segment an anatomical structure
  and track it through the video. Runs locally on Apple Silicon (MPS) or CPU;
  weights are downloaded once from Hugging Face.
- **Privacy / PHI review** — a guided, resumable PHI review stepper, a redaction
  tool that burns opaque boxes over on-screen identifiers, metadata stripping on
  every export, a pre-export attestation checklist, and a configurable
  (non-cloud-synced) storage location.
- **Slides and stills** — title/body slides that are inserted between clips
  (pushing the video later), cover footage, or overlay it; image overlays; and
  "Take Still" frame capture that inherits redactions.
- **Narration and audio** — record or import tracks, preview them on the timeline,
  and mix them into exports with per-track timing and volume.
- **Captions** — generated from transcript segments, previewed on the canvas,
  burned in at export or exported as an SRT/VTT sidecar.
- **Export** — H.264 MP4 with quality presets and automatic frame-rate selection,
  export history, and a written report in the project's `Export Reports` folder.
- **Media linking and project library** — add individual files or link a video
  folder on an external drive while keeping the source files in place. Finder/
  File Explorer drag-and-drop, a recent-project library with neutral previews, durations,
  missing-media warnings, explicit relinking, and search/sort are also supported.
- **Appearance** — Light, Dark, or System theme, chosen on first launch and
  switchable any time from View → Appearance.

## Install

### macOS

Download the [Apple Silicon disk image](https://github.com/v7sm25qk5v-ui/NeuroEdit/releases/download/v1.3.0-alpha.4/NeuroEdit-v1.3.0-alpha.4-macOS-unsigned.dmg)
or [ZIP](https://github.com/v7sm25qk5v-ui/NeuroEdit/releases/download/v1.3.0-alpha.4/NeuroEdit-v1.3.0-alpha.4-macOS-unsigned.zip).
Open the disk image or extract the ZIP, then drag `NeuroEdit.app` into Applications.

The Mac app has an ad-hoc signature only. It lacks an Apple Developer ID
signature and notarization. macOS may show a developer warning.

### Windows

Download the [Windows installer](https://github.com/v7sm25qk5v-ui/NeuroEdit/releases/download/v1.3.0-alpha.4/NeuroEdit-v1.3.0-alpha.4-Windows-Setup.exe).
The installer is unsigned and Windows may show a SmartScreen warning.

### Verify a download

GitHub Actions signs an attestation linking each file to its build. To verify
the disk image with GitHub CLI, run this in the download folder. For the ZIP
or Windows installer, substitute its filename.

```sh
gh attestation verify NeuroEdit-v1.3.0-alpha.4-macOS-unsigned.dmg --repo v7sm25qk5v-ui/NeuroEdit --source-ref refs/tags/v1.3.0-alpha.4
```

The Windows installer is built by CI from the same source as macOS. Runtime UI
verification on Windows is still pending; testers should capture toolbar
screenshots at 100%, 125%, and 150% display scaling.

The downloadable installers are editor-only and do not include the optional
SAM/PyTorch runtime. Use a source build with the `[sam]` extra for segmentation.

## In-app updates

Updater-enabled builds provide **Help → Check for Updates…** to view release
notes, download a verified update, and choose **Install and Restart**. The app
saves your work and reopens the same saved project after restarting. Checks only
contact GitHub when requested; project media stays local.

Builds from v0.5.19-alpha onward include the updater and can update to
v1.3.0-alpha.4 in the app. Older versions must install manually once.
On macOS, a read-only running copy can update a single identical writable copy
in `/Applications` or `~/Applications`. Older updater builds may still require
a one-time manual installation if macOS translocates them. Source checkouts and
read-only apps without a matching installed copy use manual installation. See
[updater implementation and validation](desktop/docs/IN_APP_UPDATES.md).

## Clinical Disclaimer

NeuroEdit is not a medical device, is not FDA-cleared, and is not intended for
diagnosis, treatment, or clinical decision-making. Users are responsible for
patient consent, institutional authorization, de-identification, PHI review, and
compliance with all applicable policies and laws before sharing any exported
video.

## Development

The active application lives in `desktop/`. See
[desktop/README.md](desktop/README.md) for the SAM3 setup and architecture, and
[desktop/docs/ARCHITECTURE.md](desktop/docs/ARCHITECTURE.md) for the full module map.

```bash
cd desktop
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"   # add ".[sam]" for SAM segmentation
python -m neuroedit_desktop
```

Run the quality checks (the release gate):

```bash
cd desktop
ruff check src tests scripts
python -m pytest tests/ -q
```

### QA tooling

- `python scripts/make_smoothness_fixture.py --register` — builds a synthetic
  test project (1080p + 4K clips, all annotation types, slides, captions, a
  missing-media case) for comparing performance across builds. No patient data.
- `python scripts/capture_baseline_screenshots.py` — renders the window, panels,
  and dialogs offscreen to `desktop/qa/screenshots/` (gitignored) for visual
  regression comparison.
- Help → **Performance Diagnostics (Developer)** (or `NEUROEDIT_DIAGNOSTICS=1`)
  logs paint/load/export/SAM timings to a per-user log outside any project
  folder — counts and durations only, never media paths or project names.

Design and QA references live in `desktop/docs/`:
[DESIGN_LANGUAGE.md](desktop/docs/DESIGN_LANGUAGE.md),
[ASSET_CHECKLIST.md](desktop/docs/ASSET_CHECKLIST.md), and
[VISUAL_QA_CHECKLIST.md](desktop/docs/VISUAL_QA_CHECKLIST.md).
