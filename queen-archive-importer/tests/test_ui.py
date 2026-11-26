import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from queen_archive.metadata import read_tags, write_tags
from queen_archive.ui.window import Window

pytestmark = pytest.mark.usefixtures("dispose_widgets")


def wait_for_task(window, errors, timeout=8):
    end = time.monotonic() + timeout
    while window.worker is not None and time.monotonic() < end:
        QTest.qWait(10)
    assert window.worker is None, "worker did not finish"
    assert not errors, errors


def test_desktop_end_to_end_and_restart(workspace, wav_file, app, monkeypatch):
    source, dest, settings, journal = workspace
    file = wav_file(source / "original.wav")
    write_tags(
        file, {"title": "Synthetic song", "artist": "Test artist", "album": "Test album", "track": "1"}
    )
    original = file.read_bytes()
    window = Window(journal)
    errors = []
    monkeypatch.setattr(window, "show_error", errors.append)
    monkeypatch.setattr(window, "confirm", lambda *args: True)
    window.source.setText(str(source))
    window.destination.setText(str(dest))
    window.write_metadata.setChecked(True)
    window.start_scan()
    wait_for_task(window, errors)
    assert window.valid_plan and window.execute_btn.isEnabled()
    assert window.model.rowCount() == 1 and not dest.exists()
    artist_column = 6
    assert window.model.setData(
        window.model.index(0, artist_column), "Edited artist", Qt.ItemDataRole.EditRole
    )
    assert not window.valid_plan and not window.execute_btn.isEnabled()
    window.replan()
    wait_for_task(window, errors)
    op = window.plan.operations[0]
    assert "Edited artist" in op.destination and op.changes == {"artist": "Edited artist"}
    assert not dest.exists()
    window.approve()
    wait_for_task(window, errors)
    assert Path(op.destination).exists() and read_tags(Path(op.destination))[0]["artist"] == "Edited artist"
    assert file.read_bytes() == original
    assert window.history_batches.rowCount() == 1
    assert window.metrics["completed"].text() == "1"
    window.close()
    restarted = Window(journal)
    assert restarted.history_batches.rowCount() == 1
    assert restarted.history_ops.rowCount() == 1
    assert restarted.source.text() == str(source)
    restarted.close()


def test_ui_cancel_scan_blocks_execution(workspace, app, monkeypatch):
    source, dest, settings, journal = workspace
    for i in range(50):
        (source / f"file-{i}.txt").write_bytes(bytes([i]) * 100000)
    window = Window(journal)
    errors = []
    monkeypatch.setattr(window, "show_error", errors.append)
    window.source.setText(str(source))
    window.destination.setText(str(dest))
    window.start_scan()
    window._cancel()
    wait_for_task(window, errors)
    assert window.partial and not window.valid_plan
    assert not window.execute_btn.isEnabled() and not dest.exists()
    window.close()


def test_ui_filter_checkboxes_and_missing_origins(workspace, app, monkeypatch):
    source, dest, settings, journal = workspace
    (source / "one.txt").write_text("one")
    (source / "two.pdf").write_text("two")
    window = Window(journal)
    window.resize(1100, 760)
    window.show()
    app.processEvents()
    assert window.minimumSizeHint().width() <= 1100
    errors = []
    monkeypatch.setattr(window, "show_error", errors.append)
    window.source.setText(str(source))
    window.destination.setText(str(dest))
    window.start_scan()
    wait_for_task(window, errors)
    window.search.setText("one.txt")
    assert window.proxy.rowCount() == 1
    window.select_visible(False)
    assert sum(o.selected for o in window.plan.operations) == 1
    index = window.model.index(0, 5)
    assert "Липсва" in window.model.data(index, Qt.ItemDataRole.ToolTipRole)
    window.close()
