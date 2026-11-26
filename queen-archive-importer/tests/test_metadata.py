import shutil
import subprocess
from pathlib import Path

import pytest
from mutagen.flac import FLAC
from mutagen.id3 import APIC, TXXX

from queen_archive.metadata import audio_digest, extract_artwork, read_tags, write_tags
from queen_archive.organizer import Engine
from queen_archive.rules import build_plan
from queen_archive.scanner import scan


@pytest.fixture(
    params=[
        ("wav", None),
        ("mp3", "libmp3lame"),
        ("flac", "flac"),
        ("m4a", "aac"),
        ("mp4", "aac"),
        ("ogg", "libvorbis"),
        ("opus", "libopus"),
        ("aiff", "pcm_s16be"),
    ]
)
def audio_file(request, tmp_path, wav_file):
    source = wav_file(tmp_path / "source.wav")
    extension, codec = request.param
    if codec is None:
        return source
    exe = shutil.which("ffmpeg")
    if not exe:
        pytest.skip("Optional ffmpeg is required to synthesize this format")
    output = tmp_path / f"sample.{extension}"
    subprocess.run(
        [exe, "-v", "error", "-y", "-i", str(source), "-c:a", codec, str(output)],
        check=True,
        capture_output=True,
    )
    return output


def test_all_formats_read_write_payload_unchanged(audio_file):
    before = audio_digest(audio_file)
    fields = {
        "title": "Synthetic title",
        "artist": "Synthetic artist",
        "albumartist": "Various",
        "album": "Test album",
        "date": "2000-01-02",
        "genre": "Test",
        "track": "1",
        "tracktotal": "12",
        "disc": "2",
        "disctotal": "3",
        "composer": "A",
        "comment": "Test comment",
        "label": "Test label",
        "catalog": "TEST-001",
        "barcode": "0000",
        "media": "CD",
        "edition": "Synthetic",
    }
    write_tags(audio_file, fields)
    actual, fmt, duration, artwork = read_tags(audio_file)
    assert actual == fields
    assert duration > 0 and fmt and artwork == 0
    assert audio_digest(audio_file) == before
    write_tags(audio_file, {"title": "Edited", "comment": ""})
    actual = read_tags(audio_file)[0]
    assert actual["title"] == "Edited" and "comment" not in actual
    assert actual["tracktotal"] == "12"
    assert audio_digest(audio_file) == before


def test_wav_engine_edit_backup_and_rollback(workspace, wav_file):
    src, _, settings, journal = workspace
    file = wav_file(src / "synthetic.wav")
    before = file.read_bytes()
    settings.mode = "metadata"
    settings.write_metadata = True
    records = scan(settings).records
    plan = build_plan(records, settings, {records[0].id: {"title": "Manual title"}})
    result = Engine(journal).execute(plan, approved=True)
    assert result.completed == 1 and result.failed == 0
    assert read_tags(file)[0]["title"] == "Manual title"
    row = journal.operations(plan.id)[0]
    assert Path(row["backup"]).read_bytes() == before
    Engine(journal).rollback(plan.id, approved=True)
    assert file.read_bytes() == before


def test_metadata_failure_never_changes_original(workspace, wav_file, monkeypatch):
    import queen_archive.organizer as module

    src, _, settings, journal = workspace
    file = wav_file(src / "synthetic.wav")
    before = file.read_bytes()
    settings.mode, settings.write_metadata = "metadata", True
    records = scan(settings).records
    plan = build_plan(records, settings, {records[0].id: {"title": "Manual"}})

    def corrupt(path, changes):
        path.write_bytes(b"invalid partial tag output")
        raise OSError("simulated tag failure")

    monkeypatch.setattr(module, "write_tags", corrupt)
    assert Engine(journal).execute(plan, approved=True).failed == 1
    assert file.read_bytes() == before


def test_preserve_unrelated_id3_and_artwork(tmp_path, wav_file):
    file = wav_file(tmp_path / "test.wav")
    write_tags(file, {"title": "Before"})
    from mutagen.wave import WAVE

    audio = WAVE(file)
    audio.tags.add(TXXX(encoding=3, desc="DO NOT TOUCH", text=["value"]))
    audio.tags.add(APIC(encoding=3, mime="image/png", type=3, desc="cover", data=b"synthetic artwork"))
    audio.save()
    write_tags(file, {"title": "After"})
    assert WAVE(file).tags["TXXX:DO NOT TOUCH"].text == ["value"]
    assert extract_artwork(file) == [("image/png", b"synthetic artwork")]


def test_unsupported_archival_field_is_rejected(tmp_path, wav_file):
    file = wav_file(tmp_path / "test.wav")
    before = file.read_bytes()
    with pytest.raises(ValueError):
        write_tags(file, {"venue": "Somewhere"})
    assert file.read_bytes() == before


def test_engine_metadata_copy_every_format(audio_file, workspace):
    source, dest, settings, journal = workspace
    file = source / audio_file.name
    shutil.copy2(audio_file, file)
    original = file.read_bytes()
    settings.write_metadata = True
    records = scan(settings).records
    assert records[0].kind == "audio"
    plan = build_plan(records, settings, {records[0].id: {"title": "Manual synthetic title"}})
    result = Engine(journal).execute(plan, approved=True)
    assert result.completed == 1 and result.failed == 0, result.messages
    assert file.read_bytes() == original
    assert read_tags(Path(plan.operations[0].destination))[0]["title"] == "Manual synthetic title"


def test_vorbis_alias_clear_regression(tmp_path, wav_file):
    exe = shutil.which("ffmpeg")
    if not exe:
        pytest.skip("optional ffmpeg")
    source = wav_file(tmp_path / "source.wav")
    file = tmp_path / "test.flac"
    subprocess.run([exe, "-v", "error", "-i", str(source), str(file)], check=True, capture_output=True)
    audio = FLAC(file)
    audio["tracknumber"] = "1/10"
    audio["totaltracks"] = "10"
    audio["label"] = "Original label"
    audio.save()
    assert read_tags(file)[0]["tracktotal"] == "10"
    write_tags(file, {"track": "2", "label": "", "tracktotal": ""})
    values = read_tags(file)[0]
    assert values["track"] == "2" and "label" not in values and "tracktotal" not in values
