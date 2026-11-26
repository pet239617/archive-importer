import json
from pathlib import Path

import pytest

from queen_archive.cli import main
from queen_archive.csv_import import load_edits
from queen_archive.models import Plan
from queen_archive.runtime import InstanceLock
from queen_archive.scanner import scan
from queen_archive.storage import Journal


def test_cli_scan_apply_history_recover_rollback(workspace, tmp_path, capsys):
    source, dest, settings, journal = workspace
    (source / "sample.txt").write_text("synthetic archive file")
    plan = tmp_path / "plan.json"
    state = tmp_path / "cli-state"
    assert (
        main(
            [
                "--state-dir",
                str(state),
                "scan",
                "--source",
                str(source),
                "--destination",
                str(dest),
                "--output",
                str(plan),
            ]
        )
        == 0
    )
    assert not state.exists() and not dest.exists()
    loaded = Plan.from_dict(json.loads(plan.read_text()))
    assert len(loaded.operations) == 1
    assert main(["--state-dir", str(state), "apply", str(plan)]) == 1
    assert not dest.exists()
    assert main(["--state-dir", str(state), "apply", str(plan), "--approve"]) == 0
    assert main(["--state-dir", str(state), "history", "--batch", loaded.id]) == 0
    assert main(["--state-dir", str(state), "recover", loaded.id]) == 0
    assert main(["--state-dir", str(state), "rollback", loaded.id, "--approve"]) == 0
    assert not Path(loaded.operations[0].destination).exists()
    assert (source / "sample.txt").exists()


def test_cli_does_not_overwrite_plan(workspace, tmp_path):
    source, dest, settings, journal = workspace
    (source / "a.txt").write_text("data")
    existing = tmp_path / "existing.json"
    existing.write_text("preserve")
    assert main(["scan", "--source", str(source), "--destination", str(dest), "--output", str(existing)]) == 1
    assert existing.read_text() == "preserve" and not dest.exists()


def test_csv_input_validation_and_manual_edits(workspace, tmp_path):
    source, dest, settings, journal = workspace
    (source / "a.txt").write_text("test")
    records = scan(settings).records
    file = tmp_path / "metadata.csv"
    file.write_text("path,title,artist\na.txt,Manual,Artist\n", encoding="utf-8")
    assert load_edits(file, records, source) == {records[0].id: {"title": "Manual", "artist": "Artist"}}
    file.write_text("path,title\n../escape,Title\n")
    with pytest.raises(ValueError):
        load_edits(file, records, source)
    file.write_text("path,title\na.txt,A\na.txt,B\n")
    with pytest.raises(ValueError):
        load_edits(file, records, source)


def test_single_instance_lock(tmp_path):
    with InstanceLock(tmp_path):
        with pytest.raises(RuntimeError):
            with InstanceLock(tmp_path):
                pass
    with InstanceLock(tmp_path):
        pass


def test_settings_presets_and_migration_guard(tmp_path):
    import sqlite3

    path = tmp_path / "journal.sqlite3"
    journal = Journal(path)
    journal.set_setting("test", {"text": "Български"})
    journal.save_preset("Profile", {"mode": "copy"})
    assert Journal(path).setting("test") == {"text": "Български"}
    assert journal.presets()["Profile"] == {"mode": "copy"}
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=999")
    with pytest.raises(RuntimeError):
        Journal(path)


def test_unknown_existing_database_is_never_initialized(tmp_path):
    import sqlite3

    path = tmp_path / "journal.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE queen_catalog(id INTEGER PRIMARY KEY)")
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match="Непозната"):
        Journal(path)
    assert path.read_bytes() == original
