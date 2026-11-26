from __future__ import annotations

import re
import unicodedata
from collections import defaultdict

from .models import FileRecord


def normalized(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value).casefold()).strip()


def detect(records: list[FileRecord], archive: list[FileRecord] | None = None) -> None:
    exact: dict[str, list[FileRecord]] = defaultdict(list)
    potential: dict[tuple[str, str], list[FileRecord]] = defaultdict(list)
    all_records = records + (archive or [])
    for record in all_records:
        if record.sha256 and not record.errors:
            exact[record.sha256].append(record)
        artist = normalized(record.metadata.get("artist", ""))
        title = normalized(record.metadata.get("title", ""))
        if artist and title:
            potential[(artist, title)].append(record)
    for record in records:
        record.duplicates.clear()
        record.duplicate_status = "none"
        matches = [r for r in exact.get(record.sha256, []) if r.source != record.source]
        if matches:
            record.duplicate_status = "exact"
            record.duplicates = [f"SHA-256 {record.sha256}: {r.source}" for r in matches[:50]]
            if len(matches) > 50:
                record.duplicates.append(f"Общо {len(matches)} точни съвпадения; показани са първите 50 пътя")
            continue
        key = (normalized(record.metadata.get("artist", "")), normalized(record.metadata.get("title", "")))
        for other in potential.get(key, []):
            if other.source == record.source:
                continue
            if (
                record.duration is not None
                and other.duration is not None
                and abs(record.duration - other.duration) > 2
            ):
                continue
            record.duplicate_status = "potential"
            delta = (
                f", Δ={abs(record.duration - other.duration):.2f}s"
                if record.duration is not None and other.duration is not None
                else ", липсва продължителност"
            )
            record.duplicates.append(
                f"Съвпадат изпълнител и заглавие{delta}: {other.source} (не доказва идентичност)"
            )
            if len(record.duplicates) == 50:
                record.duplicates.append("Списъкът за преглед е ограничен до 50 възможни съвпадения")
                break
