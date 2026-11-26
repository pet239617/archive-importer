from pathlib import Path

import pytest

from queen_archive.hashing import sha256_file
from queen_archive.jobs import Control
from queen_archive.organizer import Engine
from queen_archive.rules import build_plan
from queen_archive.scanner import scan


def prepare(workspace, mode="copy", count=1):
    source, dest, settings, journal = workspace
    settings.mode = mode
    for i in range(count):
        (source / f"{i}.txt").write_text(f"file {i}")
    return build_plan(scan(settings).records, settings), journal


def test_approval_required(workspace):
    plan, journal = prepare(workspace)
    with pytest.raises(PermissionError):
        Engine(journal).execute(plan)
    assert not Path(plan.destination_root).exists()
    assert not journal.batches()


@pytest.mark.parametrize("mode", ["copy", "move", "rename"])
def test_copy_move_rename_and_rollback(workspace, mode):
    source, dest, settings, journal = workspace
    (source / "old.txt").write_text("preserve these bytes")
    settings.mode = mode
    settings.generic_filename_template = "new.{ext}"
    plan = build_plan(scan(settings).records, settings)
    op = plan.operations[0]
    result = Engine(journal).execute(plan, approved=True)
    assert result.completed == 1 and result.failed == 0
    assert sha256_file(Path(op.destination)) == op.record.sha256
    assert Path(op.record.source).exists() == (mode == "copy")
    Engine(journal).rollback(plan.id, approved=True)
    assert Path(op.record.source).read_text() == "preserve these bytes"
    assert not Path(op.destination).exists()
    assert journal.operations(plan.id)[0]["state"] == "rolled_back"


def test_preflight_changed_source_and_destination(workspace):
    plan, journal = prepare(workspace)
    op = plan.operations[0]
    Path(op.record.source).write_text("changed")
    with pytest.raises(OSError):
        Engine(journal).execute(plan, approved=True)
    assert not Path(plan.destination_root).exists()
    assert not journal.batches()


def test_race_destination_never_overwritten(workspace, monkeypatch):
    import queen_archive.organizer as module

    plan, journal = prepare(workspace)
    original_publish = module.publish

    def race(stage, dst, root):
        dst.write_text("external content")
        original_publish(stage, dst, root)

    monkeypatch.setattr(module, "publish", race)
    result = Engine(journal).execute(plan, approved=True)
    assert result.failed == 1
    assert Path(plan.operations[0].destination).read_text() == "external content"
    assert Path(plan.operations[0].record.source).exists()


def test_cancel_large_batch_and_resume(workspace):
    plan, journal = prepare(workspace, "move", 40)
    control = Control()

    def progress(event):
        if event.phase == "execute" and event.current == 5:
            control.cancel()

    result = Engine(journal, control, progress).execute(plan, approved=True)
    assert result.cancelled and result.completed == 4
    assert sum(Path(o.record.source).exists() for o in plan.operations) == 36
    retried = Engine(journal).retry(plan.id, approved=True)
    assert retried.completed == 36
    assert all(r["state"] == "completed" for r in journal.operations(plan.id))


def test_copy_error_keeps_original_and_retry(workspace, monkeypatch):
    import queen_archive.organizer as module

    plan, journal = prepare(workspace, "move")
    real = module.copy_verified

    def fail(src, dst, *args):
        dst.write_bytes(b"partial")
        raise OSError("simulated disk full")

    monkeypatch.setattr(module, "copy_verified", fail)
    result = Engine(journal).execute(plan, approved=True)
    assert result.failed == 1 and Path(plan.operations[0].record.source).exists()
    assert not Path(plan.operations[0].destination).exists()
    monkeypatch.setattr(module, "copy_verified", real)
    assert Engine(journal).retry(plan.id, approved=True).completed == 1


def test_crash_after_publish_keeps_source_and_recovers(workspace, monkeypatch):
    import queen_archive.organizer as module

    plan, journal = prepare(workspace, "move")
    real = module.publish

    class Crash(BaseException):
        pass

    def crash(stage, dst, root):
        real(stage, dst, root)
        raise Crash()

    monkeypatch.setattr(module, "publish", crash)
    with pytest.raises(Crash):
        Engine(journal).execute(plan, approved=True)
    op = plan.operations[0]
    assert Path(op.record.source).exists() and Path(op.destination).exists()
    Engine(journal).recover(plan.id)
    assert journal.operations(plan.id)[0]["state"] == "needs_review"
    Engine(journal).rollback(plan.id, approved=True)
    assert Path(op.record.source).exists() and not Path(op.destination).exists()


def test_interrupted_staging_cleaned_and_retry(workspace):
    plan, journal = prepare(workspace)
    journal.create_batch(plan)
    op = plan.operations[0]
    target = Path(op.destination)
    target.parent.mkdir(parents=True)
    temp = target.parent / f".qai-{op.id}.tmp"
    temp.write_text("partial")
    journal.update(op.id, "staging", temp=str(temp))
    Engine(journal).recover(plan.id)
    assert not temp.exists()
    assert Engine(journal).retry(plan.id, approved=True).completed == 1


def test_rollback_refuses_changed_output(workspace):
    plan, journal = prepare(workspace, "move")
    Engine(journal).execute(plan, approved=True)
    dst = Path(plan.operations[0].destination)
    dst.write_text("new external edit")
    messages = Engine(journal).rollback(plan.id, approved=True)
    assert "Блокирано" in messages[0]
    assert dst.read_text() == "new external edit"
    assert journal.operations(plan.id)[0]["state"] == "rollback_blocked"


def test_tampered_plan_rejected(workspace, tmp_path):
    plan, journal = prepare(workspace)
    plan.operations[0].destination = str(tmp_path / "escape.txt")
    with pytest.raises(ValueError):
        Engine(journal).execute(plan, approved=True)


def test_symlink_destination_after_preview_rejected(workspace, tmp_path):
    plan, journal = prepare(workspace)
    dest = Path(plan.destination_root)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    try:
        dest.symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError):
        Engine(journal).execute(plan, approved=True)
    assert not list(elsewhere.iterdir())


def test_real_cross_filesystem_move_and_rollback(workspace):
    import tempfile

    source, dest, settings, journal = workspace
    memory_fs = Path("/dev/shm")
    if not memory_fs.is_dir() or memory_fs.stat().st_dev == source.stat().st_dev:
        pytest.skip("No second writable test filesystem available")
    try:
        temporary = tempfile.TemporaryDirectory(prefix="qai-test-", dir=memory_fs)
    except OSError:
        pytest.skip("Second test filesystem is not writable")
    with temporary as directory:
        original = source / "asset.txt"
        original.write_text("synthetic cross-filesystem bytes")
        settings.destination = str(Path(directory) / "archive")
        settings.mode = "move"
        plan = build_plan(scan(settings).records, settings)
        result = Engine(journal).execute(plan, approved=True)
        assert result.completed == 1 and not original.exists()
        target = Path(plan.operations[0].destination)
        assert target.stat().st_dev != source.stat().st_dev
        assert target.read_text() == "synthetic cross-filesystem bytes"
        Engine(journal).rollback(plan.id, approved=True)
        assert original.read_text() == "synthetic cross-filesystem bytes" and not target.exists()
