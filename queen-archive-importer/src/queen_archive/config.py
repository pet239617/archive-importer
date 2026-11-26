from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

STANDARD_FIELDS = (
    "title",
    "artist",
    "albumartist",
    "album",
    "date",
    "genre",
    "track",
    "tracktotal",
    "disc",
    "disctotal",
    "composer",
    "comment",
    "label",
    "catalog",
    "barcode",
    "media",
    "edition",
)
ARCHIVE_FIELDS = ("collection", "venue", "location", "tour", "concert_date", "source")
ALL_FIELDS = STANDARD_FIELDS + ARCHIVE_FIELDS


def data_directory() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "QueenArchiveImporter"
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))) / "queen-archive-importer"


@dataclass
class Settings:
    source: str = ""
    destination: str = ""
    recursive: bool = True
    extensions: list[str] = field(default_factory=list)  # empty = all regular files
    exclusions: list[str] = field(default_factory=lambda: ["*.part", "*.tmp", ".qai-*"])
    mode: str = "copy"
    filename_template: str = "{track:02d} - {title}.{ext}"
    folder_template: str = "{artist}/[{year} - ]{album}"
    generic_filename_template: str = "{stem}.{ext}"
    generic_folder_template: str = "Assets/{kind}"
    duplicate_policy: str = "review"  # review / skip / retain
    collision_policy: str = "review"  # review / skip / unique
    case: str = "preserve"
    replacement: str = "_"
    max_component: int = 180
    max_path: int = 240
    write_metadata: bool = False
    metadata_fields: list[str] = field(default_factory=lambda: list(STANDARD_FIELDS))
    normalization: bool = True
    scan_archive: bool = False

    def validate(self) -> None:
        for field_name in (
            "source",
            "destination",
            "filename_template",
            "folder_template",
            "generic_filename_template",
            "generic_folder_template",
            "replacement",
        ):
            if not isinstance(getattr(self, field_name), str) or "\x00" in getattr(self, field_name):
                raise ValueError(f"{field_name}: очаква се текст без NUL")
        for field_name in ("recursive", "write_metadata", "normalization", "scan_archive"):
            if type(getattr(self, field_name)) is not bool:
                raise ValueError(f"{field_name}: очаква се true / false")
        for field_name in ("max_component", "max_path"):
            if type(getattr(self, field_name)) is not int:
                raise ValueError(f"{field_name}: очаква се цяло число")
        for field_name in ("extensions", "exclusions", "metadata_fields"):
            value = getattr(self, field_name)
            if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
                raise ValueError(f"{field_name}: очаква се списък от текстови стойности")
        if self.mode not in {"copy", "move", "rename", "metadata"}:
            raise ValueError("Невалиден режим")
        if self.duplicate_policy not in {"review", "skip", "retain"}:
            raise ValueError("Невалидна политика за дубликати")
        if self.collision_policy not in {"review", "skip", "unique"}:
            raise ValueError("Невалидна политика за конфликти")
        if self.case not in {"preserve", "lower", "upper"}:
            raise ValueError("Невалиден регистър")
        if not 32 <= self.max_component <= 240 or not 64 <= self.max_path <= 32700:
            raise ValueError("Невалидни ограничения за дължина на пътя")
        if len(self.replacement) != 1 or self.replacement in '<>:"/\\|?* .' or ord(self.replacement) < 32:
            raise ValueError("Заместването трябва да е един безопасен символ")
        if set(self.metadata_fields) - set(STANDARD_FIELDS):
            raise ValueError("Неподдържано поле за вградени тагове")
        if not isinstance(self.extensions, list) or not isinstance(self.exclusions, list):
            raise ValueError("Разширенията и изключенията трябва да са списъци")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, values: dict[str, Any]) -> Settings:
        unknown = set(values) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"Непознати настройки: {sorted(unknown)}")
        obj = cls(**values)
        obj.validate()
        return obj


PRESETS: dict[str, dict[str, Any]] = {
    "Албум — преглед на таговете": {},
    "Запазване на оригиналните имена": {"filename_template": "{stem}.{ext}", "folder_template": "{kind}"},
    "Студиен албум": {"folder_template": "{artist}/Studio Albums/[{year} - ]{album}/[Disc {disc:02d}]"},
    "Концерт — ръчно зададена дата": {"folder_template": "{artist}/Live/{concert_date} - {venue}"},
    "Сингли": {"folder_template": "{artist}/Singles/[{year} - ]{album}"},
    "Компилации": {"folder_template": "{artist}/Compilations/{album}"},
    "Бокссет / издание": {"folder_template": "{artist}/Box Sets/{album}/{edition}/[Disc {disc:02d}]"},
    "Демо / интервю": {
        "folder_template": "{artist}/{collection}/{album}",
        "filename_template": "{title}.{ext}",
    },
    "Обложки и документи": {
        "extensions": ["jpg", "jpeg", "png", "webp", "pdf"],
        "generic_folder_template": "Assets/{kind}",
    },
    "Само преименуване": {"mode": "rename"},
}
