from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .models import Plan, now
from .security import reject_links

APPLICATION_ID = 0x51414931  # QAI1


class Journal:
    """One short-lived connection per operation; safe for the GUI worker thread.

    FULL synchronous commits bracket filesystem publication and source removal.
    The journal is operational history, never an authoritative music catalog.
    """

    def __init__(self, path: Path):
        self.path = path.absolute()
        reject_links(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        reject_links(self.path)
        with self.connection() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise RuntimeError("Журналът е от по-нова версия на приложението")
            if version == 1 and db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
                raise RuntimeError("Файлът не е разпознат като вътрешен QAI журнал")
            if version == 0:
                if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchone():
                    raise RuntimeError("Непозната съществуваща база; вътрешният журнал няма да я променя")
                db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE presets (name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE batches (id TEXT PRIMARY KEY, created TEXT NOT NULL, status TEXT NOT NULL,
                    plan TEXT NOT NULL, error TEXT NOT NULL DEFAULT '');
                CREATE TABLE operations (id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id),
                    state TEXT NOT NULL, payload TEXT NOT NULL, output_hash TEXT NOT NULL DEFAULT '',
                    backup TEXT NOT NULL DEFAULT '', temp TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
                    updated TEXT NOT NULL);
                CREATE INDEX operations_batch ON operations(batch_id);
                CREATE TABLE events (id INTEGER PRIMARY KEY, operation_id TEXT, at TEXT NOT NULL,
                    state TEXT NOT NULL, detail TEXT NOT NULL);
                CREATE TABLE sync_jobs (id TEXT PRIMARY KEY, operation_id TEXT NOT NULL, status TEXT NOT NULL,
                    spec TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL);
                PRAGMA user_version=1;
                PRAGMA application_id=1363233073;
                COMMIT;
                """)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def setting(self, key: str, default: Any = None) -> Any:
        with self.connection() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        with self.connection() as db:
            db.execute(
                "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value, ensure_ascii=False)),
            )

    def presets(self) -> dict[str, dict[str, Any]]:
        with self.connection() as db:
            return {
                r[0]: json.loads(r[1]) for r in db.execute("SELECT name,value FROM presets ORDER BY name")
            }

    def save_preset(self, name: str, settings: dict[str, Any]) -> None:
        if not name.strip():
            raise ValueError("Въведете име на профила")
        with self.connection() as db:
            db.execute(
                "INSERT INTO presets VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                (name.strip(), json.dumps(settings, ensure_ascii=False)),
            )

    def create_batch(self, plan: Plan) -> None:
        with self.connection() as db:
            db.execute(
                "INSERT INTO batches(id,created,status,plan) VALUES (?,?,?,?)",
                (plan.id, now(), "running", json.dumps(plan.to_dict(), ensure_ascii=False)),
            )
            for op in plan.operations:
                state = "pending" if op.selected and op.state == "ready" else "skipped"
                db.execute(
                    "INSERT INTO operations(id,batch_id,state,payload,updated) VALUES (?,?,?,?,?)",
                    (op.id, plan.id, state, json.dumps(op.to_dict(), ensure_ascii=False), now()),
                )

    def update(self, op_id: str, state: str, **fields: str) -> None:
        if set(fields) - {"output_hash", "backup", "temp", "error"}:
            raise ValueError("Непознато поле на журнала")
        assignments = ["state=?", "updated=?"] + [f"{key}=?" for key in fields]
        with self.connection() as db:
            db.execute(
                f"UPDATE operations SET {','.join(assignments)} WHERE id=?",
                (state, now(), *fields.values(), op_id),
            )
            db.execute(
                "INSERT INTO events(operation_id,at,state,detail) VALUES (?,?,?,?)",
                (op_id, now(), state, json.dumps(fields, ensure_ascii=False)),
            )

    def batch_status(self, batch_id: str, state: str, error: str = "") -> None:
        with self.connection() as db:
            db.execute("UPDATE batches SET status=?,error=? WHERE id=?", (state, error, batch_id))

    def batches(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connection() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT id,created,status,error FROM batches ORDER BY created DESC LIMIT ?", (limit,)
                )
            ]

    def batch_plan(self, batch_id: str) -> Plan:
        with self.connection() as db:
            row = db.execute("SELECT plan FROM batches WHERE id=?", (batch_id,)).fetchone()
        if row is None:
            raise ValueError("Непозната сесия")
        return Plan.from_dict(json.loads(row[0]))

    def operations(self, batch_id: str | None = None) -> list[dict[str, Any]]:
        with self.connection() as db:
            query = "SELECT * FROM operations"
            return [
                dict(r)
                for r in db.execute(
                    query + (" WHERE batch_id=?" if batch_id else "") + " ORDER BY rowid",
                    (batch_id,) if batch_id else (),
                )
            ]

    def counts(self) -> dict[str, int]:
        with self.connection() as db:
            return {r[0]: r[1] for r in db.execute("SELECT state,COUNT(*) FROM operations GROUP BY state")}

    def clear_finished_history(self) -> int:
        """Only copy-only batches without backups/sync jobs may be removed.

        Never removes archive files, rollback material, or unresolved work.
        """
        deleted = 0
        with self.connection() as db:
            for row in db.execute("SELECT id,plan FROM batches WHERE status='completed'").fetchall():
                plan = Plan.from_dict(json.loads(row[1]))
                if any(o.mode != "copy" for o in plan.operations):
                    continue
                ids = [
                    r[0]
                    for r in db.execute(
                        "SELECT id FROM operations WHERE batch_id=? AND (backup<>'' OR state NOT IN ('completed','skipped','rolled_back'))",
                        (row[0],),
                    )
                ]
                synced = db.execute(
                    "SELECT 1 FROM sync_jobs WHERE operation_id IN (SELECT id FROM operations WHERE batch_id=?)",
                    (row[0],),
                ).fetchone()
                if ids or synced:
                    continue
                db.execute(
                    "DELETE FROM events WHERE operation_id IN (SELECT id FROM operations WHERE batch_id=?)",
                    (row[0],),
                )
                db.execute("DELETE FROM operations WHERE batch_id=?", (row[0],))
                db.execute("DELETE FROM batches WHERE id=?", (row[0],))
                deleted += 1
        return deleted
