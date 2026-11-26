import sqlite3

import pytest

from queen_archive.database import Mapping, SyncService, schema
from queen_archive.organizer import Engine
from queen_archive.rules import build_plan
from queen_archive.scanner import scan


def setup_catalog(workspace, tmp_path, ddl=None):
    src, dest, settings, journal = workspace
    (src / "file.txt").write_text("synthetic file")
    plan = build_plan(scan(settings).records, settings)
    Engine(journal).execute(plan, approved=True)
    path = tmp_path / "external.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute(
            ddl
            or "CREATE TABLE files(id INTEGER PRIMARY KEY, checksum TEXT NOT NULL UNIQUE, path TEXT NOT NULL, title TEXT)"
        )
    mapping = Mapping("files", "checksum", {"checksum": "sha256", "path": "file_path", "title": "title"})
    return journal, plan, path, mapping


def test_schema_inspection_mapping_and_explicit_approval(workspace, tmp_path):
    journal, plan, path, mapping = setup_catalog(workspace, tmp_path)
    before = path.read_bytes()
    assert schema(path)["files"]["unique_keys"] == ["checksum", "id"]
    mapping.validate(schema(path))
    service = SyncService(journal)
    preview = service.preview(plan.id, path, mapping)
    assert preview[0]["action"] == "insert" and path.read_bytes() == before
    with pytest.raises(PermissionError):
        service.apply(preview, approved=True)
    assert path.read_bytes() == before
    service.apply(preview, approved=True, enabled=True)
    assert service.history()[0]["status"] == "synced"
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    service.apply(preview, approved=True, enabled=True)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1


def test_mapping_rejects_unknown_and_nonunique(workspace, tmp_path):
    _, _, path, _ = setup_catalog(workspace, tmp_path)
    structure = schema(path)
    for mapping in [
        Mapping("made_up", "a", {"a": "sha256"}),
        Mapping("files", "path", {"path": "file_path", "checksum": "sha256"}),
        Mapping("files", "checksum", {"checksum": "made_up", "path": "file_path"}),
        Mapping("files", "checksum", {"checksum": "sha256"}),
    ]:
        with pytest.raises(ValueError):
            mapping.validate(structure)


def test_sync_failure_and_safe_retry(workspace, tmp_path):
    journal, plan, path, mapping = setup_catalog(
        workspace,
        tmp_path,
        "CREATE TABLE files(id INTEGER PRIMARY KEY, checksum TEXT NOT NULL UNIQUE, path TEXT NOT NULL, title TEXT, allowed INTEGER NOT NULL CHECK(allowed=1))",
    )
    mapping.constants["allowed"] = 1
    service = SyncService(journal)
    items = service.preview(plan.id, path, mapping)
    # Inject a transaction-level I/O failure; file operations remain complete.
    real = service._apply_one

    def fail(item):
        raise sqlite3.OperationalError("simulated database locked")

    service._apply_one = fail
    service.apply(items, approved=True, enabled=True)
    assert service.history()[0]["status"] == "failed"
    assert journal.operations(plan.id)[0]["state"] == "completed"
    service._apply_one = real
    service.retry(approved=True, enabled=True)
    assert service.history()[0]["status"] == "synced"


def test_concurrent_db_change_requires_new_preview(workspace, tmp_path):
    journal, plan, path, mapping = setup_catalog(workspace, tmp_path)
    service = SyncService(journal)
    items = service.preview(plan.id, path, mapping)
    item = items[0]
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO files(checksum,path,title) VALUES (?,?,?)",
            (item["values"]["checksum"], "external path", "external title"),
        )
    service.apply(items, approved=True, enabled=True)
    assert service.history()[0]["status"] == "failed"
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT title FROM files").fetchone()[0] == "external title"


def test_commit_then_journal_failure_retry_is_idempotent(workspace, tmp_path):
    journal, plan, path, mapping = setup_catalog(workspace, tmp_path)
    service = SyncService(journal)
    items = service.preview(plan.id, path, mapping)
    service._apply_one(items[0])  # simulate committed write before status is persisted
    service.apply(items, approved=True, enabled=True)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1


def test_rollback_blocks_stale_db_sync(workspace, tmp_path):
    journal, plan, path, mapping = setup_catalog(workspace, tmp_path)
    service = SyncService(journal)
    items = service.preview(plan.id, path, mapping)
    Engine(journal).rollback(plan.id, approved=True)
    service.apply(items, approved=True, enabled=True)
    assert service.history()[0]["status"] == "failed"


def test_real_foreign_key_failure_transaction_and_retry(workspace, tmp_path):
    journal, plan, path, mapping = setup_catalog(
        workspace,
        tmp_path,
        "CREATE TABLE files(id INTEGER PRIMARY KEY, checksum TEXT NOT NULL UNIQUE, path TEXT NOT NULL, title TEXT, entity_id INTEGER NOT NULL REFERENCES entities(id))",
    )
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE entities(id INTEGER PRIMARY KEY)")
    mapping.constants["entity_id"] = 42
    service = SyncService(journal)
    preview = service.preview(plan.id, path, mapping)
    service.apply(preview, enabled=True, approved=True)
    assert service.history()[0]["status"] == "failed"
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
        db.execute("INSERT INTO entities(id) VALUES (42)")
    service.retry(enabled=True, approved=True)
    assert service.history()[0]["status"] == "synced"


def test_db_affinity_preserves_text_and_idempotent_size(workspace, tmp_path):
    journal, plan, path, mapping = setup_catalog(
        workspace,
        tmp_path,
        "CREATE TABLE files(id INTEGER PRIMARY KEY, checksum TEXT NOT NULL UNIQUE, path TEXT NOT NULL, title TEXT, size TEXT)",
    )
    mapping.columns["size"] = "size"
    service = SyncService(journal)
    preview = service.preview(plan.id, path, mapping)
    assert isinstance(preview[0]["values"]["size"], str)
    service._apply_one(preview[0])
    service.apply(preview, enabled=True, approved=True)
    assert service.history()[0]["status"] == "synced"


def test_numeric_column_cannot_coerce_a_text_code(workspace, tmp_path):
    journal, plan, path, mapping = setup_catalog(
        workspace,
        tmp_path,
        "CREATE TABLE files(id INTEGER PRIMARY KEY, checksum INTEGER NOT NULL UNIQUE, path TEXT NOT NULL, title TEXT)",
    )
    with pytest.raises(ValueError, match="числова"):
        SyncService(journal).preview(plan.id, path, mapping)
