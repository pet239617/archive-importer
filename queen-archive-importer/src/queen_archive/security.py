from __future__ import annotations

import os
import stat
from pathlib import Path


class UnsafePath(ValueError):
    pass


def reject_links(path: Path) -> None:
    path = path.absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise UnsafePath(f"Символна връзка / junction не се допуска: {part}")


def root_path(value: str, *, must_exist: bool = False) -> Path:
    if not value.strip():
        raise UnsafePath("Изберете директория")
    path = Path(value).expanduser().absolute()
    reject_links(path)
    if must_exist and not path.is_dir():
        raise UnsafePath(f"Директорията не съществува: {path}")
    if path.exists() and not path.is_dir():
        raise UnsafePath(f"Пътят не е директория: {path}")
    return path.resolve(strict=False)


def inside(path: Path, root: Path, *, allow_root: bool = False) -> Path:
    if ".." in path.parts:
        raise UnsafePath("Не се допуска '..' в пътя")
    reject_links(path)
    resolved = path.resolve(strict=False)
    resolved_root = root.resolve(strict=False)
    if not resolved.is_relative_to(resolved_root) or (resolved == resolved_root and not allow_root):
        raise UnsafePath(f"Пътят е извън избраната директория: {path}")
    return resolved


def regular(path: Path) -> os.stat_result:
    reject_links(path)
    info = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise UnsafePath(f"Не е обикновен файл: {path}")
    return info


def path_key(path: Path) -> str:
    # Conservatively model Windows case-insensitive paths on every platform.
    import unicodedata

    return unicodedata.normalize("NFC", str(path.absolute())).casefold()
