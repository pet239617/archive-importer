import gc
import os
import wave
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from queen_archive.config import Settings
from queen_archive.storage import Journal


@pytest.fixture
def workspace(tmp_path):
    source, dest = tmp_path / "incoming", tmp_path / "archive"
    source.mkdir()
    settings = Settings(
        source=str(source),
        destination=str(dest),
        filename_template="{stem}.{ext}",
        folder_template="Audio",
        duplicate_policy="retain",
    )
    return source, dest, settings, Journal(tmp_path / "state" / "journal.sqlite3")


@pytest.fixture
def wav_file():
    def create(path: Path):
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(8000)
            out.writeframes(b"\0\0\x20\x00" * 4000)
        return path

    return create


@pytest.fixture(scope="session")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def dispose_widgets(app):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    yield
    for widget in QApplication.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    gc.collect()
