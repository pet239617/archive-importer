from __future__ import annotations

import hashlib
from pathlib import Path

from .jobs import Control, Progress, ProgressCallback
from .security import regular

CHUNK = 1024 * 1024


def sha256_file(path: Path, control: Control | None = None, progress: ProgressCallback | None = None) -> str:
    before = regular(path)
    digest = hashlib.sha256()
    count = 0
    with path.open("rb") as stream:
        while True:
            if control:
                control.checkpoint()
            block = stream.read(CHUNK)
            if not block:
                break
            digest.update(block)
            count += len(block)
            if progress:
                progress(Progress("hash", path=str(path), done_bytes=count, total_bytes=before.st_size))
    after = regular(path)
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
    ):
        raise OSError(f"Файлът се промени по време на четене: {path}")
    return digest.hexdigest()
