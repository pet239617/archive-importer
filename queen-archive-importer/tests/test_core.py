import hashlib
from pathlib import Path

import pytest

from queen_archive.config import Settings
from queen_archive.duplicates import detect
from queen_archive.hashing import sha256_file
from queen_archive.jobs import Control, Progress
from queen_archive.models import FileRecord
from queen_archive.rules import TemplateError, build_plan, render, sanitize
from queen_archive.scanner import classify, scan
from queen_archive.security import UnsafePath, inside, root_path


@pytest.mark.parametrize(
    "name,kind",
    [
        ("a.MP3", "audio"),
        ("a.flac", "audio"),
        ("a.m4a", "audio"),
        ("a.opus", "audio"),
        ("a.aiff", "audio"),
        ("a.MP4", "video"),
        ("a.png", "image"),
        ("a.pdf", "document"),
        ("a.bin", "other"),
    ],
)
def test_classify(name, kind):
    assert classify(Path(name)) == kind


def test_scan_hash_filter_and_no_changes(workspace):
    src, dst, settings, _ = workspace
    (src / "file.txt").write_bytes(b"Queen" * 1024)
    (src / "nested").mkdir()
    (src / "nested" / "b.txt").write_text("data")
    (src / "skip.tmp").write_text("skip")
    before = {str(p): p.stat().st_mtime_ns for p in src.rglob("*")}
    found = scan(settings)
    assert len(found.records) == 2
    record = next(r for r in found.records if r.source.endswith("file.txt"))
    assert record.sha256 == hashlib.sha256(b"Queen" * 1024).hexdigest()
    assert not dst.exists()
    assert before == {str(p): p.stat().st_mtime_ns for p in src.rglob("*")}
    settings.recursive = False
    assert len(scan(settings).records) == 1
    settings.extensions = ["pdf"]
    assert not scan(settings).records


def test_symlink_not_followed(workspace, tmp_path):
    src, _, settings, _ = workspace
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.txt").write_text("outside")
    try:
        (src / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("OS does not permit symlink creation")
    result = scan(settings)
    assert not result.records and result.warnings
    with pytest.raises(UnsafePath):
        root_path(str(src / "link"))


def test_unreadable_is_recorded(workspace, monkeypatch):
    import queen_archive.scanner as module

    src, _, settings, _ = workspace
    (src / "bad.dat").write_text("data")

    def fail(*args):
        raise PermissionError("denied")

    monkeypatch.setattr(module, "sha256_file", fail)
    result = scan(settings)
    assert result.records[0].errors == ["denied"]
    assert build_plan(result.records, settings).operations[0].state == "blocked"


def test_cancellation_partial_scan(workspace):
    src, _, settings, _ = workspace
    for i in range(100):
        (src / f"{i}.txt").write_text(str(i))
    control = Control()

    def on_progress(event: Progress):
        if event.phase == "scan" and event.current == 3:
            control.cancel()

    found = scan(settings, control, on_progress)
    assert found.cancelled and len(found.records) == 3


def test_exact_and_potential_evidence():
    a = FileRecord("a", sha256="aa", metadata={"title": "Song", "artist": "Queen"}, duration=30)
    b = FileRecord("b", sha256="aa")
    c = FileRecord("c", sha256="bb", metadata={"title": "song", "artist": "QUEEN"}, duration=31)
    detect([a, b, c])
    assert a.duplicate_status == b.duplicate_status == "exact"
    assert c.duplicate_status == "potential" and "не доказва" in c.duplicates[0]
    c.duration = 100
    detect([a, b, c])
    assert c.duplicate_status == "none"


def test_template_optional_unicode_and_safety():
    settings = Settings()
    assert (
        render("{track:02d} - {title}.{ext}", {"track": "1", "title": "A/B", "ext": "flac"}, settings)
        == "01 - A_B.flac"
    )
    assert render("[{disc:02d} - ]{title}", {"title": "test"}, settings) == "test"
    assert sanitize("CON.txt", settings) == "_CON.txt"
    assert sanitize("e\u0301", settings) == "é"
    for template in ("{__class__}", "{title.upper}", "{title!r}", "{track:99999d}"):
        with pytest.raises(TemplateError):
            render(template, {"title": "a", "track": "1"}, settings)
    with pytest.raises(TemplateError, match="Липсва"):
        render("{album}", {}, settings)


def test_path_escape(workspace):
    src, dest, settings, _ = workspace
    with pytest.raises(UnsafePath):
        inside(src / ".." / "outside", src)
    (src / "a.txt").write_text("a")
    records = scan(settings).records
    settings.generic_folder_template = "../outside"
    assert build_plan(records, settings).operations[0].state == "blocked"
    settings.generic_folder_template = "{artist}"
    op = build_plan(records, settings, {records[0].id: {"artist": "../../outside"}}).operations[0]
    assert op.state == "ready" and Path(op.destination).is_relative_to(dest)


def test_dry_run_collision_and_unique(workspace):
    src, dest, settings, _ = workspace
    (src / "a.txt").write_text("a")
    (src / "b.txt").write_text("b")
    settings.generic_filename_template = "same.{ext}"
    records = scan(settings).records
    plan = build_plan(records, settings)
    assert sorted(o.state for o in plan.operations) == ["blocked", "ready"]
    assert not dest.exists()
    settings.collision_policy = "unique"
    plan = build_plan(records, settings)
    assert all(o.state == "ready" for o in plan.operations)
    assert len({o.destination.casefold() for o in plan.operations}) == 2
    assert not dest.exists()


def test_missing_metadata_not_invented(workspace, wav_file):
    src, _, settings, _ = workspace
    wav_file(src / "01 - Unknown.wav")
    settings.filename_template = "{track:02d} - {title}.{ext}"
    result = scan(settings)
    assert result.records[0].metadata == {}
    assert build_plan(result.records, settings).operations[0].state == "blocked"


def test_sha256_changes_during_read(tmp_path, monkeypatch):
    file = tmp_path / "file"
    file.write_bytes(b"abc")

    def progress(_):
        file.write_bytes(b"abcd")

    with pytest.raises(OSError, match="промени"):
        sha256_file(file, progress=progress)


def test_extensionless_files_and_long_unicode_components(workspace):
    source, dest, settings, journal = workspace
    (source / "README").write_text("generic asset without extension")
    settings.max_path = 1000
    records = scan(settings).records
    assert build_plan(records, settings).operations[0].state == "ready"
    settings.generic_filename_template = "{title}"
    op = build_plan(records, settings, {records[0].id: {"title": "音" * 200}}).operations[0]
    assert op.state == "ready"
    assert len(Path(op.destination).name.encode("utf-8")) <= 255


def test_manual_windows_device_and_path_limit_are_blocked(workspace):
    source, dest, settings, journal = workspace
    (source / "file.txt").write_text("asset")
    records = scan(settings).records
    for name in ("NUL.txt", "unsafe:name.txt", "trailing .txt."):
        plan = build_plan(records, settings, destinations={records[0].id: str(dest / name)})
        assert plan.operations[0].state == "blocked"
    settings.max_path = 64
    assert build_plan(records, settings).operations[0].state == "blocked"


@pytest.mark.parametrize(
    "values",
    [
        {"recursive": "false"},
        {"write_metadata": 1},
        {"max_path": "240"},
        {"metadata_fields": "title"},
        {"extensions": [1]},
    ],
)
def test_invalid_config_types_rejected(values):
    with pytest.raises(ValueError):
        Settings.from_dict(values)


def test_thousand_file_read_only_plan(workspace):
    source, dest, settings, journal = workspace
    for index in range(1000):
        (source / f"asset-{index:04d}.txt").write_text(f"Synthetic asset {index}")
    result = scan(settings)
    assert len(result.records) == 1000
    plan = build_plan(result.records, settings)
    assert all(o.state == "ready" for o in plan.operations)
    assert len({o.destination for o in plan.operations}) == 1000
    assert not dest.exists()
