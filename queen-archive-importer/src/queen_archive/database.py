"""Optional SQLite catalog adapter; inspect -> map -> preview -> explicit sync.

Only existing ordinary SQLite tables with a single-column unique key are writable.
There is no automatic DDL, guessing of entities, network DB, or deletion API.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import ALL_FIELDS
from .hashing import sha256_file
from .jobs import Control, Progress, ProgressCallback
from .models import Operation, now, uid
from .security import regular
from .storage import Journal

PROPERTIES = {"file_path", "file_name", "sha256", "size", "kind", "format", "duration"} | set(ALL_FIELDS)


def affinity(declared: str) -> str:
    value = declared.upper()
    if "INT" in value:
        return "INTEGER"
    if any(word in value for word in ("CHAR", "CLOB", "TEXT")):
        return "TEXT"
    if not value or "BLOB" in value:
        return "BLOB"
    if any(word in value for word in ("REAL", "FLOA", "DOUB")):
        return "REAL"
    return "NUMERIC"


def normalize_values(values: dict[str, Any], table: dict[str, Any]) -> dict[str, Any]:
    """Preserve text exactly; do not silently coerce archival codes into numbers."""
    columns = {c["name"]: c for c in table["columns"]}
    output = {}
    for key, value in values.items():
        column = columns[key]
        kind = affinity(column["type"])
        if value is None:
            if column["notnull"]:
                raise ValueError(f"Липсва стойност за NOT NULL колоната: {key}")
        elif kind == "TEXT":
            value = str(value)
        elif kind in {"INTEGER", "REAL", "NUMERIC"}:
            if type(value) not in {int, float} or (kind == "INTEGER" and int(value) != value):
                raise ValueError(
                    f"{key}: числова колона не приема текстово архивно поле; изберете подходяща колона"
                )
            if kind == "REAL":
                value = float(value)
        elif kind == "BLOB":
            raise ValueError(f"{key}: BLOB/недекларирана колона е извън поддържания mapping")
        output[key] = value
    return output


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def connect(path: Path, *, write: bool = False) -> sqlite3.Connection:
    regular(path)
    db = sqlite3.connect(
        path.resolve().as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True, timeout=10
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    if not write:
        db.execute("PRAGMA query_only=ON")
    return db


def schema(path: Path) -> dict[str, Any]:
    db = connect(path)
    try:
        result: dict[str, Any] = {}
        for row in db.execute(
            "SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ):
            name, ddl = row[0], row[1] or ""
            columns = [dict(c) for c in db.execute(f"PRAGMA table_xinfo({quote(name)})")]
            unique: list[str] = []
            pk = [c["name"] for c in columns if c["pk"]]
            if len(pk) == 1:
                unique += pk
            for index in db.execute(f"PRAGMA index_list({quote(name)})"):
                if index["unique"] and not index["partial"]:
                    names = [c["name"] for c in db.execute(f"PRAGMA index_info({quote(index['name'])})")]
                    if len(names) == 1 and names[0]:
                        unique += names
            triggers = [
                r[0]
                for r in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (name,)
                )
            ]
            result[name] = {
                "columns": columns,
                "unique_keys": sorted(set(unique)),
                "triggers": triggers,
                "virtual": "CREATE VIRTUAL" in ddl.upper(),
                "foreign_keys": [dict(r) for r in db.execute(f"PRAGMA foreign_key_list({quote(name)})")],
            }
        return result
    finally:
        db.close()


@dataclass
class Mapping:
    table: str
    key_column: str
    columns: dict[str, str]  # target column -> file property
    constants: dict[str, Any] = field(default_factory=dict)  # explicit existing entity IDs, etc.

    def validate(self, structure: dict[str, Any]) -> None:
        if self.table not in structure:
            raise ValueError("Таблицата не съществува")
        table = structure[self.table]
        if table["virtual"] or table["triggers"]:
            raise ValueError("Записът в virtual таблици или таблици с triggers е блокиран в тази версия")
        columns = {c["name"]: c for c in table["columns"] if not c.get("hidden")}
        if not self.columns or (set(self.columns) | set(self.constants)) - set(columns):
            raise ValueError("Mapping съдържа непознати/генерирани колони")
        if set(self.columns) & set(self.constants):
            raise ValueError("Колона има две стойности")
        if self.key_column not in self.columns or self.key_column not in table["unique_keys"]:
            raise ValueError("Ключът трябва да е mapped колона с едноколонен UNIQUE / PRIMARY KEY")
        if set(self.columns.values()) - PROPERTIES:
            raise ValueError("Непознато изходно поле")
        for column in columns.values():
            automatic_pk = (
                column["pk"]
                and column["type"].upper() == "INTEGER"
                and len([c for c in columns.values() if c["pk"]]) == 1
            )
            if (
                column["notnull"]
                and column["dflt_value"] is None
                and not automatic_pk
                and column["name"] not in self.columns
                and column["name"] not in self.constants
            ):
                raise ValueError(f"Липсва задължителна колона: {column['name']}")
        if any(not isinstance(v, (str, int, float, type(None))) for v in self.constants.values()):
            raise ValueError("Константите трябва да са текст, число или null")


class SyncService:
    def __init__(
        self, journal: Journal, control: Control | None = None, progress: ProgressCallback | None = None
    ):
        self.journal = journal
        self.control = control or Control()
        self.progress = progress

    def _external(self, path: Path) -> None:
        info, internal = regular(path), regular(self.journal.path)
        if path.resolve() == self.journal.path.resolve() or (info.st_dev, info.st_ino) == (
            internal.st_dev,
            internal.st_ino,
        ):
            raise ValueError("Вътрешният журнал не е външен каталог")

    def preview(self, batch_id: str, path: Path, mapping: Mapping) -> list[dict[str, Any]]:
        self._external(path)
        structure = schema(path)
        mapping.validate(structure)
        db = connect(path)
        output: list[dict[str, Any]] = []
        try:
            for row in self.journal.operations(batch_id):
                self.control.checkpoint()
                if row["state"] != "completed":
                    continue
                op = Operation.from_dict(json.loads(row["payload"]))
                target = Path(op.destination)
                if sha256_file(target, self.control) != row["output_hash"]:
                    raise OSError("Файлът е променен след импорта; синхронизацията е блокирана")
                properties = {
                    **op.metadata,
                    "file_path": str(target),
                    "file_name": target.name,
                    "sha256": row["output_hash"],
                    "size": target.stat().st_size,
                    "kind": op.record.kind,
                    "format": op.record.format,
                    "duration": op.record.duration,
                }
                values = normalize_values(
                    {column: properties.get(prop) for column, prop in mapping.columns.items()}
                    | mapping.constants,
                    structure[mapping.table],
                )
                key = values[mapping.key_column]
                if key is None or key == "":
                    raise ValueError("Ключът няма стойност")
                before = db.execute(
                    f"SELECT {','.join(quote(c) for c in values)} FROM {quote(mapping.table)} WHERE {quote(mapping.key_column)}=?",
                    (key,),
                ).fetchone()
                info = regular(path)
                output.append(
                    {
                        "id": uid(),
                        "operation_id": op.id,
                        "path": str(path.resolve()),
                        "identity": [info.st_dev, info.st_ino],
                        "mapping": asdict(mapping),
                        "schema": structure,
                        "values": values,
                        "before": dict(before) if before else None,
                        "action": "update" if before else "insert",
                        "file_path": str(target),
                        "file_hash": row["output_hash"],
                    }
                )
        finally:
            db.close()
        return output

    def apply(
        self, items: list[dict[str, Any]], *, enabled: bool = False, approved: bool = False
    ) -> list[str]:
        if not enabled or not approved:
            raise PermissionError("Включете записите в каталога и одобрете отделно DB прегледа")
        messages: list[str] = []
        for index, item in enumerate(items, 1):
            self.control.checkpoint()
            if self.progress:
                self.progress(Progress("database", index, len(items), item["file_path"]))
            with self.journal.connection() as local:
                existing = local.execute(
                    "SELECT spec,status FROM sync_jobs WHERE id=?", (item["id"],)
                ).fetchone()
                if existing:
                    if json.loads(existing["spec"]) != item:
                        raise ValueError("Спецификацията на задачата е променена")
                    if existing["status"] == "synced":
                        continue
                else:
                    local.execute(
                        "INSERT INTO sync_jobs(id,operation_id,status,spec,updated) VALUES (?,?,?,?,?)",
                        (
                            item["id"],
                            item["operation_id"],
                            "pending",
                            json.dumps(item, ensure_ascii=False),
                            now(),
                        ),
                    )
            try:
                self._apply_one(item)
                status, message = "synced", f"Синхронизирано: {item['file_path']}"
                error = ""
            except Exception as exc:
                status, error = "failed", str(exc)
                message = f"Несинхронизирано {item['file_path']}: {exc}"
            with self.journal.connection() as local:
                local.execute(
                    "UPDATE sync_jobs SET status=?,error=?,updated=? WHERE id=?",
                    (status, error, now(), item["id"]),
                )
            messages.append(message)
        return messages

    def _apply_one(self, item: dict[str, Any]) -> None:
        rows = {r["id"]: r for r in self.journal.operations()}
        row = rows.get(item["operation_id"])
        if not row or row["state"] != "completed" or row["output_hash"] != item["file_hash"]:
            raise ValueError("Файловата операция не е в завършено състояние")
        operation = Operation.from_dict(json.loads(row["payload"]))
        if operation.destination != item["file_path"]:
            raise ValueError("Несъответстващ файлов път")
        if sha256_file(Path(item["file_path"])) != item["file_hash"]:
            raise OSError("Файлът е променен; първо нов преглед")
        path = Path(item["path"])
        self._external(path)
        info = regular(path)
        if [info.st_dev, info.st_ino] != item["identity"]:
            raise OSError("Файлът на каталога е заменен")
        structure = schema(path)
        mapping = Mapping(**item["mapping"])
        mapping.validate(structure)
        if structure != item["schema"]:
            raise ValueError("Схемата е променена; първо нов преглед")
        values = item["values"]
        if set(values) != set(mapping.columns) | set(mapping.constants):
            raise ValueError("Невалиден набор от колони")
        if normalize_values(values, structure[mapping.table]) != values:
            raise ValueError("Непроверени типове в DB предложението")
        db = connect(path, write=True)
        try:
            db.execute("BEGIN IMMEDIATE")
            key = values[mapping.key_column]
            query = f"SELECT {','.join(quote(c) for c in values)} FROM {quote(mapping.table)} WHERE {quote(mapping.key_column)}=?"
            current_row = db.execute(query, (key,)).fetchone()
            current = dict(current_row) if current_row else None
            if current == values:
                db.commit()  # idempotent retry after commit/journal interruption
                return
            if current != item["before"]:
                raise ValueError("Записът е променен след прегледа; първо нов преглед")
            if current is None:
                db.execute(
                    f"INSERT INTO {quote(mapping.table)} ({','.join(quote(c) for c in values)}) VALUES ({','.join('?' for _ in values)})",
                    tuple(values.values()),
                )
            else:
                changed = [c for c in values if c != mapping.key_column]
                if changed:
                    db.execute(
                        f"UPDATE {quote(mapping.table)} SET {','.join(quote(c) + '=?' for c in changed)} WHERE {quote(mapping.key_column)}=?",
                        (*[values[c] for c in changed], key),
                    )
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def retry(self, *, approved: bool = False, enabled: bool = False) -> list[str]:
        with self.journal.connection() as db:
            items = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT spec FROM sync_jobs WHERE status IN ('pending','failed') ORDER BY rowid"
                )
            ]
        return self.apply(items, approved=approved, enabled=enabled)

    def history(self) -> list[dict[str, Any]]:
        with self.journal.connection() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT id,operation_id,status,error,updated FROM sync_jobs ORDER BY updated DESC"
                )
            ]
