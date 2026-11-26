from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field


class Cancelled(Exception):
    """User requested cancellation at a safe checkpoint."""


@dataclass
class Progress:
    phase: str
    current: int = 0
    total: int = 0
    path: str = ""
    done_bytes: int = 0
    total_bytes: int = 0


ProgressCallback = Callable[[Progress], None]


@dataclass
class Control:
    cancelled: threading.Event = field(default_factory=threading.Event)
    paused: threading.Event = field(default_factory=threading.Event)

    def checkpoint(self) -> None:
        while self.paused.is_set():
            if self.cancelled.wait(0.1):
                raise Cancelled("Отменено от потребителя")
        if self.cancelled.is_set():
            raise Cancelled("Отменено от потребителя")

    def cancel(self) -> None:
        self.cancelled.set()

    def pause(self, value: bool) -> None:
        self.paused.set() if value else self.paused.clear()
