import sqlite3

import pytest
from test_ui import wait_for_task

from queen_archive.organizer import Engine
from queen_archive.rules import build_plan
from queen_archive.scanner import scan
from queen_archive.ui.window import Window

pytestmark = pytest.mark.usefixtures("dispose_widgets")


def test_desktop_database_inspection_mapping_preview_and_sync(workspace, tmp_path, app, monkeypatch):
    source, dest, settings, journal = workspace
    (source / "asset.txt").write_text("Synthetic file")
    plan = build_plan(scan(settings).records, settings)
    Engine(journal).execute(plan, approved=True)
    catalog = tmp_path / "catalog.sqlite3"
    with sqlite3.connect(catalog) as db:
        db.execute(
            "CREATE TABLE files(id INTEGER PRIMARY KEY, checksum TEXT NOT NULL UNIQUE, path TEXT NOT NULL)"
        )
    window = Window(journal)
    errors = []
    monkeypatch.setattr(window, "show_error", errors.append)
    monkeypatch.setattr(window, "confirm", lambda *args: True)
    window.db_path.setText(str(catalog))
    window.inspect_database()
    wait_for_task(window, errors)
    assert window.db_table.currentText() == "files"
    assert window.mapping_table.rowCount() == 3
    window.db_key.setCurrentText("checksum")
    for row in range(window.mapping_table.rowCount()):
        column = window.mapping_table.item(row, 0).text()
        choice = window.mapping_table.cellWidget(row, 2)
        if column in {"checksum", "path"}:
            choice.setCurrentIndex(choice.findData("sha256" if column == "checksum" else "file_path"))
    window.preview_database()
    wait_for_task(window, errors)
    assert len(window.db_preview) == 1 and window.db_apply.isEnabled()
    with sqlite3.connect(catalog) as db:
        assert db.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
    window.db_enabled.setChecked(True)
    window.apply_database()
    wait_for_task(window, errors)
    with sqlite3.connect(catalog) as db:
        assert db.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    assert window.db_history.rowCount() == 1
    window.close()
