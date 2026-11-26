from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass, field
from pathlib import Path

from .config import Settings
from .hashing import sha256_file
from .jobs import Cancelled, Control, Progress, ProgressCallback
from .metadata import mp4_media_kind, read_tags
from .models import FileRecord
from .security import regular, root_path

AUDIO = {".mp3", ".flac", ".m4a", ".ogg", ".oga", ".opus", ".wav", ".wave", ".aif", ".aiff"}
VIDEO = {".mp4", ".m4v", ".mkv", ".avi", ".mov", ".webm", ".mpg", ".mpeg", ".ts", ".vob"}
IMAGES = {".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".webp", ".bmp"}


def classify(path: Path) -> str:
    ext = path.suffix.lower()
    return (
        "audio"
        if ext in AUDIO
        else "video"
        if ext in VIDEO
        else "image"
        if ext in IMAGES
        else "document"
        if ext == ".pdf"
        else "other"
    )


@dataclass
class ScanResult:
    records: list[FileRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cancelled: bool = False


def scan(
    settings: Settings,
    control: Control | None = None,
    progress: ProgressCallback | None = None,
    *,
    archive: bool = False,
) -> ScanResult:
    """Read-only traversal. Symlinks, junctions and non-regular files are skipped."""
    settings.validate()
    control = control or Control()
    root = root_path(settings.destination if archive else settings.source, must_exist=True)
    other_root = Path(settings.destination).absolute().resolve(strict=False) if settings.destination else None
    extensions = {"." + e.lower().lstrip(".") for e in settings.extensions}
    result = ScanResult()
    stack = [root]
    try:
        while stack:
            control.checkpoint()
            directory = stack.pop()
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        control.checkpoint()
                        path = Path(entry.path)
                        relative = path.relative_to(root).as_posix()
                        if any(
                            fnmatch.fnmatchcase(relative.casefold(), p.casefold())
                            or fnmatch.fnmatchcase(entry.name.casefold(), p.casefold())
                            for p in settings.exclusions
                        ):
                            continue
                        if entry.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                            result.warnings.append(f"Пропусната връзка: {path}")
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if not archive and other_root and path.resolve() == other_root:
                                result.warnings.append(f"Архивът е изключен от входното сканиране: {path}")
                            elif settings.recursive:
                                stack.append(path)
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            result.warnings.append(f"Пропуснат специален файл: {path}")
                            continue
                        if extensions and path.suffix.lower() not in extensions:
                            continue
                        record = FileRecord(source=str(path), kind=classify(path))
                        try:
                            before = regular(path)
                            record.size, record.mtime_ns = before.st_size, before.st_mtime_ns
                            record.device, record.inode = before.st_dev, before.st_ino
                            record.sha256 = sha256_file(path, control, progress)
                            if path.suffix.lower() == ".mp4":
                                try:
                                    record.kind = mp4_media_kind(path)
                                except Exception as exc:
                                    record.warnings.append(f"MP4 класификацията не е потвърдена: {exc}")
                            if record.kind == "audio" or path.suffix.lower() == ".mp4":
                                try:
                                    record.metadata, record.format, record.duration, record.artwork_count = (
                                        read_tags(path)
                                    )
                                    record.provenance = {k: "embedded" for k in record.metadata}
                                    if path.suffix.lower() == ".mp4" and record.kind != "audio":
                                        record.warnings.append(
                                            "MP4 е класифициран като видео; таговете са само за преглед"
                                        )
                                except Exception as exc:
                                    record.warnings.append(f"Таговете не са прочетени: {exc}")
                            after = regular(path)
                            if (before.st_size, before.st_mtime_ns, before.st_ino, before.st_dev) != (
                                after.st_size,
                                after.st_mtime_ns,
                                after.st_ino,
                                after.st_dev,
                            ):
                                raise OSError("Файлът се промени по време на сканиране")
                        except Cancelled:
                            raise
                        except Exception as exc:
                            record.errors.append(str(exc))
                        result.records.append(record)
                        if progress:
                            progress(Progress("scan", len(result.records), path=str(path)))
            except Cancelled:
                raise
            except OSError as exc:
                result.warnings.append(f"Недостъпна директория {directory}: {exc}")
    except Cancelled:
        result.cancelled = True
        result.warnings.append(
            "Сканирането е отменено. Списъкът е частичен; изпълнението е блокирано до ново сканиране."
        )
    return result
