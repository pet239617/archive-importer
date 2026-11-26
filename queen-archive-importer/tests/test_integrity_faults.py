from pathlib import Path

import pytest

from queen_archive.hashing import sha256_file
from queen_archive.organizer import Engine
from queen_archive.rules import build_plan
from queen_archive.scanner import scan


def test_no_clobber_unsupported_filesystem_fails_safe(workspace, monkeypatch):
    import queen_archive.organizer as module

    source, dest, settings, journal = workspace
    file = source / "asset.txt"
    file.write_text("original")
    settings.mode = "move"
    plan = build_plan(scan(settings).records, settings)

    def unsupported(*args, **kwargs):
        raise OSError("no safe publish primitive")

    monkeypatch.setattr(module, "publish", unsupported)
    result = Engine(journal).execute(plan, approved=True)
    assert result.failed == 1 and file.read_text() == "original"
    assert not Path(plan.operations[0].destination).exists()


def test_silent_audio_corruption_is_rejected(workspace, wav_file, monkeypatch):
    import queen_archive.organizer as module

    source, dest, settings, journal = workspace
    file = wav_file(source / "asset.wav")
    original = file.read_bytes()
    settings.write_metadata = True
    records = scan(settings).records
    plan = build_plan(records, settings, {records[0].id: {"title": "Changed"}})
    real = module.write_tags

    def corrupt(path, changes):
        real(path, changes)
        with path.open("r+b") as stream:
            stream.seek(100)
            stream.write(b"damaged audio payload")

    monkeypatch.setattr(module, "write_tags", corrupt)
    result = Engine(journal).execute(plan, approved=True)
    assert result.failed == 1 and file.read_bytes() == original
    assert not Path(plan.operations[0].destination).exists()


def test_failed_replace_keeps_original_and_backup(workspace, wav_file, monkeypatch):
    import queen_archive.organizer as module

    source, dest, settings, journal = workspace
    file = wav_file(source / "asset.wav")
    original = sha256_file(file)
    settings.write_metadata = True
    settings.mode = "metadata"
    records = scan(settings).records
    plan = build_plan(records, settings, {records[0].id: {"title": "Changed"}})
    real = module.os.replace

    def blocked(*args):
        raise PermissionError("simulated antivirus lock")

    monkeypatch.setattr(module.os, "replace", blocked)
    assert Engine(journal).execute(plan, approved=True).failed == 1
    assert sha256_file(file) == original
    backup = Path(journal.operations(plan.id)[0]["backup"])
    assert sha256_file(backup) == original
    monkeypatch.setattr(module.os, "replace", real)
    assert Engine(journal).retry(plan.id, approved=True).completed == 1


def test_internal_state_cannot_be_imported(workspace):
    source, dest, settings, journal = workspace
    (source / "file.txt").write_text("data")
    settings.destination = str(journal.path.parent)
    plan = build_plan(scan(settings).records, settings)
    with pytest.raises(ValueError, match="журнал"):
        Engine(journal).execute(plan, approved=True)


def test_backup_symlink_does_not_escape_state(workspace, tmp_path, wav_file):
    source, dest, settings, journal = workspace
    file = wav_file(source / "asset.wav")
    original = sha256_file(file)
    elsewhere = tmp_path / "external"
    elsewhere.mkdir()
    try:
        (journal.path.parent / "backups").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    settings.mode, settings.write_metadata = "metadata", True
    records = scan(settings).records
    plan = build_plan(records, settings, {records[0].id: {"title": "Edited"}})
    result = Engine(journal).execute(plan, approved=True)
    assert result.failed == 1 and sha256_file(file) == original
    assert not list(elsewhere.iterdir())
