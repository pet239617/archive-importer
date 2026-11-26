"""Create synthetic, copyright-free demo data in a NEW directory only."""

from __future__ import annotations

import argparse
import base64
import csv
import json
import math
import shutil
import struct
import wave
from pathlib import Path

from queen_archive.config import Settings
from queen_archive.metadata import write_tags


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path, help="A new directory; existing directories are refused")
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=False)
    source = args.directory / "incoming"
    source.mkdir()
    for index, name in enumerate(("mixed-name.wav", "another.wav", "unlabelled.wav"), 1):
        file = source / name
        with wave.open(str(file), "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(8000)
            stream.writeframes(
                b"".join(struct.pack("<h", int(2000 * math.sin(i * index / 10))) for i in range(8000))
            )
        if index != 3:
            write_tags(
                file,
                {
                    "title": f"Synthetic tone {index}",
                    "artist": "Demo Artist",
                    "album": "Demonstration",
                    "track": str(index),
                    "date": "2000",
                },
            )
    shutil.copy2(source / "mixed-name.wav", source / "exact-duplicate.wav")
    (source / "cover.png").write_bytes(
        base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
    )
    (source / "notes.txt").write_text(
        "Synthetic demonstration. No Queen recordings or catalog facts.\n", encoding="utf-8"
    )
    with (args.directory / "metadata.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["path", "title", "artist", "album", "track", "date"])
        writer.writeheader()
        writer.writerow(
            {
                "path": "unlabelled.wav",
                "title": "Synthetic tone 3",
                "artist": "Demo Artist",
                "album": "Demonstration",
                "track": "3",
                "date": "2000",
            }
        )
    settings = Settings(source=str(source.resolve()), destination=str((args.directory / "archive").resolve()))
    (args.directory / "configuration.json").write_text(
        json.dumps(settings.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Demo created: {args.directory.resolve()}")


if __name__ == "__main__":
    main()
