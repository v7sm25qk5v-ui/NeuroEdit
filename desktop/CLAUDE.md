# CLAUDE.md

NeuroEdit is a native PySide6 desktop editor for neurosurgical video. The app is in `desktop/`; the repository root holds project documents and CI. This repository is public: never commit patient data or private material.

## Read when relevant

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): module map, threading, rendering, playback, saving, undo, export, PHI and the updater. Read the section for the area you are changing.
- [docs/OPTIMIZATION_MEMORY.md](docs/OPTIMIZATION_MEMORY.md): for optimization or performance reviews only. Those reviews read and update that file, not this one.
- [docs/IN_APP_UPDATES.md](docs/IN_APP_UPDATES.md): before changing the updater, build-tag metadata or installer restart.
- [../HANDOFF.md](../HANDOFF.md) (session history) and [../TODO.md](../TODO.md) (open work). Both are long, so search them rather than reading them whole.

## Commands

Run from `desktop/`.

```bash
python3.12 -m venv .venv && source .venv/bin/activate   # new machine only; see Local setup
python -m pip install -e ".[dev]"      # add ".[sam]" for SAM segmentation (torch); then `hf auth login`
python -m neuroedit_desktop            # run the app
python -m pytest tests/test_<area>.py -q
python -m pytest tests/ -q             # full suite
ruff check src tests scripts
```

## Testing

- Run the tests for what you changed, once. Run the full suite and Ruff once at the end. Skip both if only documents changed.
- Don't re-run passing tests, benchmark, or compare old and new unless asked.
- For a bug, write a test that reproduces it first.
- For PHI redaction, export, save or migration, threading, or a bug that is hard to reproduce, check as much as you need to.
- Tests must not touch the user's real QSettings. `tests/conftest.py` redirects them.

## Working style

- State assumptions that change the result, and ask when the request is unclear. For longer work, give a short plan first.
- Write the least code that solves the problem: no unrequested features, options or abstractions.
- Match the existing style and touch only what the task needs. Remove only what your own change left unused.
- List other work worth doing at the end and leave it alone.

## Rules that are easy to break

**PHI**
- Redactions are painted opaque and last, in both the live canvas and the exporter. Never move them earlier or through the normal shape path.
- Any segment under a redaction must be re-rendered. `tests/test_redaction_export.py` locks this.
- The timeline filmstrip must keep hiding thumbnails from redacted sources.
- Every ffmpeg output strips metadata and chapters.
- The export report is not de-identified. Write it to the project's `Export Reports/`, never beside the MP4.
- An unticked required item in the export privacy gate must never be hidden.

**Threads and imports**
- Destroy workers only on the GUI thread, after their `QThread` has stopped. Never connect a worker's `deleteLater` to its own or its thread's `finished`; that crashed exports.
- A worker that may import OpenCV first calls `video_probe.preload_cv2()`.
- Keep torch and the exporter lazily imported.

**Playback and drawing**
- On macOS, everything stays in one `QGraphicsScene`. A widget over `QVideoWidget` is painted over.
- The timeline clock drives `current_time`, not `QMediaPlayer.positionChanged`.
- At a cut, swap players and surfaces. Never move a player's video output to another surface.
- Keep canvas and exporter painting in parity. Label layout goes through `annotation_label_layout` only.
- Anything new on the timeline's static layer must be added to `_static_fingerprint`.

**Data**
- `models.py` is the source of truth. New dataclass fields need defaults, or old projects and undo snapshots won't load.
- One user gesture makes one undo snapshot.
- Save As writes `project.json` only after every copy succeeds. Never overwrite an export by default.
- Opening a project must not mark it dirty.

## Releases

- The full suite and `ruff check src tests scripts` must pass before tagging. Windows tests in CI are informational.
- Commit `docs/releases/<tag>.md` before tagging, or the release job fails.
- Keep `prerelease: false` and `make_latest: "true"` in the workflow, and keep the alpha and unsigned labels in the tag and notes.
- Afterwards, check that `/releases/latest`, the installer assets and the README links point to the new tag.

## Local setup (Alan's Mac)

- `desktop/.venv` is a symlink to `~/Documents/Claude/venv`, inside iCloud Drive on purpose. Don't move it. It has no torch, so SAM features do nothing until `.[sam]` is installed. After that, a cold `import torch` can take over 90 seconds.
- If pytest seems to hang during imports, macOS has probably evicted files to iCloud. Read them back in parallel (about 32 threads).
- `/usr/local/bin/gh` can't run on this Mac. Push with `git -c credential.https://github.com.helper= -c credential.https://github.com.helper=osxkeychain push …`.
- Ignore iCloud conflict copies such as `__init__ 2.py`.

## Keeping this file short

Stay under about 120 lines. Only rules and commands belong here: test counts, dates, review logs and version history go in `HANDOFF.md` or `docs/`. When something changes, edit the existing line.
