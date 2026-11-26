from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4


def uid() -> str:
    return uuid4().hex


def now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class FileRecord:
    source: str
    size: int = 0
    mtime_ns: int = 0
    device: int = 0
    inode: int = 0
    sha256: str = ""
    kind: str = "other"
    format: str = ""
    duration: float | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    provenance: dict[str, str] = field(default_factory=dict)
    artwork_count: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    duplicate_status: str = "none"
    id: str = field(default_factory=uid)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FileRecord:
        return cls(**data)


@dataclass
class Operation:
    record: FileRecord
    destination: str
    mode: str
    changes: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, str] = field(default_factory=dict)
    provenance: dict[str, str] = field(default_factory=dict)
    selected: bool = True
    state: str = "ready"
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    id: str = field(default_factory=uid)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Operation:
        values = dict(data)
        values["record"] = FileRecord.from_dict(values["record"])
        return cls(**values)


@dataclass
class Plan:
    source_root: str
    destination_root: str
    operations: list[Operation]
    settings: dict[str, Any]
    scan_warnings: list[str] = field(default_factory=list)
    created: str = field(default_factory=now)
    id: str = field(default_factory=uid)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        values = dict(data)
        values["operations"] = [Operation.from_dict(o) for o in values["operations"]]
        return cls(**values)
