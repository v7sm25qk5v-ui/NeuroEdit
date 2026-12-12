from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any

from neuroedit_desktop.media_convert import MEDIA_DIR_NAME, is_working_copy_name
from neuroedit_desktop.models import SCHEMA_VERSION, ProjectState


def _saved_path(value: str) -> PurePath:
    windows = PureWindowsPath(value)
    return windows if windows.is_absolute() else PurePosixPath(value)


def _asset_references(data: dict):
    for clip in data.get("clips") or []:
        yield clip, "path", MEDIA_DIR_NAME
    for track in data.get("audio_tracks") or []:
        yield track, "path", "audio"
    for slide in data.get("slides") or []:
        yield slide, "image_path", "stills"
    for annotation in data.get("annotations") or []:
        yield annotation, "mask_path", "masks"
        for frame in annotation.get("mask_frames") or []:
            yield frame, "mask_path", "masks"


def _legacy_managed_name(path: PurePath, directory: str) -> bool:
    if path.parent.name != directory:
        return False
    if directory == "masks":
        return True  # only app-created annotations store mask paths here
    if directory == "audio":
        return bool(re.fullmatch(r"voice_\d+(?:_\d+)?\.m4a", path.name))
    if directory == "stills":
        return bool(re.fullmatch(r"still_\d+\.png", path.name))
    return is_working_copy_name(path.name)


def _local_asset(folder: Path, relative: PurePath) -> Path | None:
    # Project roots may be user-selected aliases. Assets inside must stay in the
    # selected tree, and either platform's saved paths can supply the suffix.
    current = folder
    for part in relative.parts:
        if part in (".", "..") or Path(part).name != part:
            return None
        current = current / part
        if current.is_symlink() or current.is_junction():
            return None
    return current if current.is_file() else None


def rebase_managed_assets(data: dict, folder: Path) -> None:
    """Prefer this project's owned assets when opening a copied or moved folder."""
    origin = data.get("managed_asset_root")
    if origin == str(folder.absolute()):
        return  # The usual case. No per-frame filesystem checks on open.
    references = [
        (item, key, directory, _saved_path(item[key]))
        for item, key, directory in _asset_references(data)
        if isinstance(item.get(key), str) and item[key]
    ]
    if isinstance(origin, str) and origin:
        origins = {_saved_path(origin)}
    else:
        # Legacy saves omitted the root. Infer it only from app-generated assets
        # that have counterparts in the opened folder.
        origins = {
            path.parent.parent for _, _, directory, path in references
            if _legacy_managed_name(path, directory)
            and _local_asset(folder, path.relative_to(path.parent.parent))
        }
    for item, key, directory, path in references:
        for origin in origins:
            if not path.is_relative_to(origin):
                continue
            relative = path.relative_to(origin)
            if len(relative.parts) < 2 or relative.parts[0] != directory:
                continue
            if local := _local_asset(folder, relative):
                item[key] = str(local)
                break


def manifest_schema_version(data: dict) -> int:
    try:
        return int(data.get("schema_version", 1))
    except (TypeError, ValueError):
        return 1


@dataclass
class ProjectStore:
    project_path: Path
    is_read_only: bool = False

    @classmethod
    def create(cls, folder: Path) -> ProjectStore:
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("masks", "audio", "stills"):
            asset_dir = folder / name
            if asset_dir.is_symlink() or asset_dir.is_junction():
                raise ValueError(f"Managed asset directory is a link: {asset_dir}")
            asset_dir.mkdir(exist_ok=True)
        return cls(project_path=folder / "project.json")

    @classmethod
    def open(cls, project_path: Path) -> tuple[ProjectStore, ProjectState]:
        data = cls.read_data(project_path)
        rebase_managed_assets(data, project_path.parent)
        project = ProjectState.from_dict(data)
        read_only = project.loaded_schema_version > SCHEMA_VERSION
        return cls(project_path=project_path, is_read_only=read_only), project

    @staticmethod
    def read_data(project_path: Path) -> dict:
        with project_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    @classmethod
    def has_newer_manifest(cls, project_path: Path) -> bool:
        try:
            return manifest_schema_version(cls.read_data(project_path)) > SCHEMA_VERSION
        except (OSError, AttributeError, ValueError):
            return False

    @staticmethod
    def preserve_unreadable(project_path: Path) -> Path:
        """Move an unreadable project file aside so nothing can overwrite it.

        Returns the preserved path. The bytes are never altered. If an identical
        preserved copy already exists (repeated launches), the original is
        dropped and that copy is returned instead of piling up duplicates.
        """
        stem = project_path.stem
        try:
            data = project_path.read_bytes()
        except OSError:
            data = None  # e.g. chmod 000: renaming needs directory, not file, permission
        for existing in sorted(project_path.parent.glob(f"{stem}.unreadable-*.json")):
            if data is None:
                break
            try:
                if existing.read_bytes() == data:
                    project_path.unlink()
                    return existing
            except OSError:
                continue
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = project_path.with_name(f"{stem}.unreadable-{stamp}.json")
        counter = 1
        while target.exists():
            counter += 1
            target = project_path.with_name(f"{stem}.unreadable-{stamp}-{counter}.json")
        os.replace(project_path, target)
        return target

    def save(self, project: ProjectState) -> None:
        self.save_data(project.to_dict())

    def save_data(self, data: dict[str, Any]) -> None:
        if self.is_read_only:
            raise PermissionError("This project was saved by a newer version. Save a compatible copy.")
        data = {**data, "managed_asset_root": str(self.project_path.parent.absolute())}
        self.project_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.project_path.parent,
                prefix=".neuroedit-project-", suffix=".tmp", delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                json.dump(data, handle, indent=2)
            os.replace(tmp_path, self.project_path)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
