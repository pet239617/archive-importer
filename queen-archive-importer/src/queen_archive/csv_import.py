from __future__ import annotations

import csv
from pathlib import Path

from .config import ALL_FIELDS
from .models import FileRecord
from .security import inside, path_key


def load_edits(path: Path, records: list[FileRecord], source_root: Path) -> dict[str, dict[str, str]]:
    """UTF-8 CSV: path + explicitly supplied field columns; empty cells clear tags."""
    lookup = {path_key(Path(r.source)): r.id for r in records}
    result: dict[str, dict[str, str]] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = reader.fieldnames or []
        if "path" not in headers or len(set(headers)) != len(headers) or set(headers) - {"path", *ALL_FIELDS}:
            raise ValueError("CSV трябва да има уникални колони: path + поддържаните полета")
        for number, row in enumerate(reader, 2):
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"CSV ред {number}: неправилен брой колони")
            source = Path(row["path"])
            source = inside(source if source.is_absolute() else source_root / source, source_root)
            record_id = lookup.get(path_key(source))
            if not record_id or record_id in result:
                raise ValueError(f"CSV ред {number}: непознат или повторен входен файл")
            result[record_id] = {k: v for k, v in row.items() if k != "path"}
    return result
