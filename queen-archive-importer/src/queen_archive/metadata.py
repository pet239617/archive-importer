"""Explicit tag adapters; writes are only called on private staged copies."""

from __future__ import annotations

import base64
import hashlib
import struct
from pathlib import Path
from typing import Any, BinaryIO

import mutagen
from mutagen.aiff import AIFF
from mutagen.flac import FLAC
from mutagen.id3 import COMM, ID3, TXXX, Frames
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

from .config import STANDARD_FIELDS
from .hashing import CHUNK
from .jobs import Control

ID3_MAP = {
    "title": "TIT2",
    "artist": "TPE1",
    "albumartist": "TPE2",
    "album": "TALB",
    "date": "TDRC",
    "genre": "TCON",
    "composer": "TCOM",
    "label": "TPUB",
    "media": "TMED",
}
CUSTOM = {"catalog": "CATALOGNUMBER", "barcode": "BARCODE", "edition": "EDITION"}
VORBIS_MAP = {
    **{f: f for f in STANDARD_FIELDS},
    "track": "tracknumber",
    "disc": "discnumber",
    "label": "organization",
    "catalog": "catalognumber",
    "comment": "description",
}
MP4_MAP = {
    "title": "\xa9nam",
    "artist": "\xa9ART",
    "albumartist": "aART",
    "album": "\xa9alb",
    "date": "\xa9day",
    "genre": "\xa9gen",
    "composer": "\xa9wrt",
    "comment": "\xa9cmt",
}


def text_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return " / ".join(text_value(v) for v in value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def pair(value: str) -> tuple[str, str]:
    pieces = value.split("/", 1)
    return pieces[0].strip(), pieces[1].strip() if len(pieces) > 1 else ""


def load(path: Path) -> Any:
    audio = mutagen.File(path, easy=False)
    if not isinstance(audio, (MP3, FLAC, MP4, OggVorbis, OggOpus, WAVE, AIFF)):
        raise ValueError("Форматът не се поддържа за тагове")
    return audio


def technical_signature(path: Path) -> tuple:
    audio = load(path)
    return (
        audio.__class__.__name__,
        *(getattr(audio.info, key, None) for key in ("length", "sample_rate", "channels", "bits_per_sample")),
    )


def mp4_media_kind(path: Path) -> str:
    """Inspect handler atoms; an MP4 with video stays generic video, not audio."""
    handlers: set[bytes] = set()
    with path.open("rb") as stream:

        def atoms(start: int, end: int, depth: int = 0) -> None:
            position = start
            while position + 8 <= end:
                stream.seek(position)
                length, name = struct.unpack(">I4s", stream.read(8))
                header = 8
                if length == 1:
                    length = struct.unpack(">Q", stream.read(8))[0]
                    header = 16
                elif length == 0:
                    length = end - position
                if length < header or position + length > end:
                    raise ValueError("Невалидна MP4 структура")
                if name in {b"moov", b"trak", b"mdia"} and depth < 3:
                    atoms(position + header, position + length, depth + 1)
                elif name == b"hdlr" and length >= header + 12:
                    stream.seek(position + header + 8)
                    handlers.add(stream.read(4))
                position += length

        atoms(0, path.stat().st_size)
    return "audio" if b"soun" in handlers and b"vide" not in handlers else "video"


def read_tags(path: Path) -> tuple[dict[str, str], str, float, int]:
    audio = load(path)
    tags = audio.tags
    values: dict[str, str] = {}
    artwork = 0
    if isinstance(audio, (MP3, WAVE, AIFF)) and tags is not None:
        for field, key in ID3_MAP.items():
            values[field] = text_value(tags.get(key))
        for field, key in CUSTOM.items():
            found = next((f for f in tags.getall("TXXX") if f.desc.upper() == key), None)
            values[field] = text_value(found.text) if found else ""
        for field, key, total in (("track", "TRCK", "tracktotal"), ("disc", "TPOS", "disctotal")):
            values[field], values[total] = pair(text_value(tags.get(key)))
        comments = tags.getall("COMM")
        comment = next((c for c in comments if c.desc == ""), comments[0] if comments else None)
        values["comment"] = text_value(comment.text) if comment else ""
        artwork = len(tags.getall("APIC"))
    elif isinstance(audio, MP4) and tags is not None:
        for field, key in MP4_MAP.items():
            values[field] = text_value(tags.get(key))
        for field in ("label", "catalog", "barcode", "media", "edition"):
            key = f"----:com.apple.iTunes:{CUSTOM.get(field, field.upper())}"
            values[field] = text_value(tags.get(key))
        for field, key, total in (("track", "trkn", "tracktotal"), ("disc", "disk", "disctotal")):
            number = tags.get(key, [(0, 0)])[0]
            values[field] = str(number[0]) if number[0] else ""
            values[total] = str(number[1]) if number[1] else ""
        artwork = len(tags.get("covr", []))
    elif tags is not None:
        for field, key in VORBIS_MAP.items():
            values[field] = text_value(tags.get(key))
        # Existing common aliases are read without deleting them on write.
        if not values.get("tracktotal"):
            values["tracktotal"] = text_value(tags.get("totaltracks"))
        if not values.get("disctotal"):
            values["disctotal"] = text_value(tags.get("totaldiscs"))
        if not values.get("label"):
            values["label"] = text_value(tags.get("label"))
        if not values.get("comment"):
            values["comment"] = text_value(tags.get("comment"))
        for field, total in (("track", "tracktotal"), ("disc", "disctotal")):
            if "/" in values.get(field, ""):
                number, combined_total = pair(values[field])
                values[field] = number
                values[total] = values.get(total) or combined_total
        artwork = (
            len(audio.pictures) if isinstance(audio, FLAC) else len(tags.get("metadata_block_picture", []))
        )
    values = {k: v for k, v in values.items() if v}
    return values, audio.__class__.__name__, float(audio.info.length), artwork


def validate_changes(changes: dict[str, str]) -> None:
    unknown = set(changes) - set(STANDARD_FIELDS)
    if unknown:
        raise ValueError(f"Само архивни/неподдържани полета: {', '.join(sorted(unknown))}")
    for field, value in changes.items():
        if not isinstance(value, str) or "\x00" in value or len(value) > 16384:
            raise ValueError(f"Невалидна стойност: {field}")
        if field in {"track", "tracktotal", "disc", "disctotal"} and value:
            if not value.isdecimal() or not 1 <= int(value) <= 65535:
                raise ValueError(f"{field}: очаква се число 1–65535")


def write_tags(path: Path, changes: dict[str, str]) -> None:
    """Never call on an original file. Caller must back up, stage and verify."""
    validate_changes(changes)
    if not changes:
        return
    previous, _, _, _ = read_tags(path)
    audio = load(path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    merged = previous | changes
    if isinstance(audio, (MP3, WAVE, AIFF)):
        assert isinstance(tags, ID3)
        for field, value in changes.items():
            if field in ID3_MAP:
                key = ID3_MAP[field]
                tags.delall(key)
                if value:
                    tags.add(Frames[key](encoding=3, text=[value]))
            elif field in CUSTOM:
                key = CUSTOM[field]
                for old in list(tags.getall("TXXX")):
                    if old.desc.upper() == key:
                        del tags[old.HashKey]
                if value:
                    tags.add(TXXX(encoding=3, desc=key, text=[value]))
            elif field == "comment":
                comments = tags.getall("COMM")
                old = next((c for c in comments if c.desc == ""), comments[0] if comments else None)
                desc, lang = (old.desc, old.lang) if old else ("", "eng")
                if old:
                    del tags[old.HashKey]
                if value:
                    tags.add(COMM(encoding=3, lang=lang, desc=desc, text=[value]))
        for field, total, key in (("track", "tracktotal", "TRCK"), ("disc", "disctotal", "TPOS")):
            if field in changes or total in changes:
                n, t = merged.get(field, ""), merged.get(total, "")
                if t and not n:
                    raise ValueError(f"{total} изисква {field}")
                tags.delall(key)
                if n:
                    tags.add(Frames[key](encoding=3, text=[f"{n}/{t}" if t else n]))
        audio.save()  # preserve unrelated frames and embedded pictures
    elif isinstance(audio, MP4):
        for field, value in changes.items():
            if field in {"track", "tracktotal", "disc", "disctotal"}:
                continue
            key = MP4_MAP.get(field, f"----:com.apple.iTunes:{CUSTOM.get(field, field.upper())}")
            tags.pop(key, None)
            if value:
                tags[key] = [value.encode("utf-8")] if key.startswith("----:") else [value]
        for field, total, key in (("track", "tracktotal", "trkn"), ("disc", "disctotal", "disk")):
            if field in changes or total in changes:
                n, t = merged.get(field, ""), merged.get(total, "")
                if t and not n:
                    raise ValueError(f"{total} изисква {field}")
                tags.pop(key, None)
                if n:
                    tags[key] = [(int(n), int(t or 0))]
        audio.save()
    else:
        for field, value in changes.items():
            key = VORBIS_MAP[field]
            if key in tags:
                del tags[key]
            aliases = {
                "tracktotal": "totaltracks",
                "disctotal": "totaldiscs",
                "label": "label",
                "comment": "comment",
            }
            if field in aliases and aliases[field] in tags:
                del tags[aliases[field]]
            if value:
                tags[key] = [value]
        # Canonicalize combined number/total only when the number is edited.
        for number, total in (("track", "tracktotal"), ("disc", "disctotal")):
            if number in changes and total not in changes and merged.get(total):
                tags[VORBIS_MAP[total]] = [merged[total]]
        audio.save()
    actual, _, _, _ = read_tags(path)
    for field, expected in changes.items():
        if actual.get(field, "") != expected:
            raise OSError(f"Проверката на записания таг е неуспешна: {field}")


def _hash_range(
    stream: BinaryIO, digest: Any, start: int, length: int, control: Control | None = None
) -> None:
    stream.seek(start)
    while length:
        if control:
            control.checkpoint()
        data = stream.read(min(CHUNK, length))
        if not data:
            raise ValueError("Неочакван край на аудиоданните")
        digest.update(data)
        length -= len(data)


def audio_digest(path: Path, control: Control | None = None) -> str:
    """Hash encoded payload, excluding tags. Reject malformed/unsupported containers.

    This checks byte preservation, not merely equal duration or decoder success.
    Ogg support is deliberately limited to a single, unchained logical stream.
    """
    audio = load(path)
    digest = hashlib.sha256()
    size = path.stat().st_size
    with path.open("rb") as f:
        if isinstance(audio, (WAVE, AIFF)):
            endian = "<" if isinstance(audio, WAVE) else ">"
            target = b"data" if isinstance(audio, WAVE) else b"SSND"
            f.seek(12)
            found = False
            while f.tell() + 8 <= size:
                chunk_id = f.read(4)
                length = struct.unpack(endian + "I", f.read(4))[0]
                start = f.tell()
                if start + length > size:
                    raise ValueError("Повреден RIFF/AIFF chunk")
                if chunk_id in {target, b"fmt " if isinstance(audio, WAVE) else b"COMM"}:
                    digest.update(chunk_id)
                    _hash_range(f, digest, start, length, control)
                    found |= chunk_id == target
                f.seek(start + length + (length % 2))
            if not found:
                raise ValueError("Липсват аудиоданни")
        elif isinstance(audio, FLAC):
            if f.read(4) != b"fLaC":
                raise ValueError("FLAC с външен ID3 header не се записва в тази версия")
            while True:
                header = f.read(4)
                if len(header) != 4:
                    raise ValueError("Повреден FLAC header")
                f.seek(int.from_bytes(header[1:], "big"), 1)
                if header[0] & 0x80:
                    break
            _hash_range(f, digest, f.tell(), size - f.tell(), control)
        elif isinstance(audio, MP3):
            head = f.read(10)
            start = 0
            if head[:3] == b"ID3":
                if any(b & 0x80 for b in head[6:10]):
                    raise ValueError("Невалиден ID3 размер")
                start = 10 + sum(b << shift for b, shift in zip(head[6:10], (21, 14, 7, 0)))
                if head[5] & 0x10:
                    start += 10
            end = size
            if size >= 128:
                f.seek(-128, 2)
                if f.read(3) == b"TAG":
                    end -= 128
            if end <= start:
                raise ValueError("Липсват MP3 frames")
            _hash_range(f, digest, start, end - start, control)
        elif isinstance(audio, MP4):
            position, found = 0, False
            while position + 8 <= size:
                f.seek(position)
                length, atom = struct.unpack(">I4s", f.read(8))
                header_size = 8
                if length == 1:
                    length = struct.unpack(">Q", f.read(8))[0]
                    header_size = 16
                elif length == 0:
                    length = size - position
                if length < header_size or position + length > size:
                    raise ValueError("Невалиден MP4 atom")
                if atom == b"mdat":
                    _hash_range(f, digest, position + header_size, length - header_size, control)
                    found = True
                position += length
            if not found:
                raise ValueError("Липсва MP4 mdat")
        elif isinstance(audio, (OggVorbis, OggOpus)):
            packet = bytearray()
            serial = None
            audio_packets = 0
            while f.tell() < size:
                if control:
                    control.checkpoint()
                head = f.read(27)
                if len(head) != 27 or head[:4] != b"OggS" or head[4] != 0:
                    raise ValueError("Невалидна Ogg страница")
                stream_id = head[14:18]
                if serial is None:
                    serial = stream_id
                elif serial != stream_id or head[5] & 2:
                    raise ValueError("Chained/multiplex Ogg не се записва")
                laces = f.read(head[26])
                if len(laces) != head[26]:
                    raise ValueError("Непълна Ogg segment table")
                for length in laces:
                    block = f.read(length)
                    if len(block) != length:
                        raise ValueError("Непълно Ogg съдържание")
                    packet.extend(block)
                    if len(packet) > 32 * 1024 * 1024:
                        raise ValueError("Ogg packet над безопасния лимит 32 MiB")
                    if length < 255:
                        if not packet.startswith((b"OpusTags", b"\x03vorbis")):
                            digest.update(struct.pack(">I", len(packet)))
                            digest.update(packet)
                            if not packet.startswith((b"OpusHead", b"\x01vorbis", b"\x05vorbis")):
                                audio_packets += 1
                        packet.clear()
            if packet or not audio_packets:
                raise ValueError("Непълни Ogg аудиоданни")
    return digest.hexdigest()


def extract_artwork(path: Path) -> list[tuple[str, bytes]]:
    """Return embedded pictures, without creating or overwriting files."""
    audio = load(path)
    if isinstance(audio, FLAC):
        return [(p.mime, p.data) for p in audio.pictures]
    if isinstance(audio, (MP3, WAVE, AIFF)):
        return [(p.mime, p.data) for p in (audio.tags.getall("APIC") if audio.tags else [])]
    if isinstance(audio, MP4):
        return [
            ("image/png" if p.imageformat == 14 else "image/jpeg", bytes(p))
            for p in (audio.tags or {}).get("covr", [])
        ]
    from mutagen.flac import Picture

    return [
        (p.mime, p.data)
        for p in (Picture(base64.b64decode(s)) for s in (audio.tags or {}).get("metadata_block_picture", []))
    ]
