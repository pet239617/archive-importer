import logging
import time

from PySide6.QtCore import QThread, Signal

from ..jobs import Cancelled, Control


class Task(QThread):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(object)

    def __init__(self, function, parent=None):
        super().__init__(parent)
        self.function = function
        self.control = Control()
        self._last = 0.0

    def report(self, event):
        current = time.monotonic()
        if event.phase not in {"hash", "copy"} or current - self._last > 0.08:
            self.progress.emit(event)
            self._last = current

    def run(self):
        try:
            self.result.emit(self.function(self.control, self.report))
        except Cancelled:
            self.error.emit("Задачата е отменена на безопасна граница")
        except Exception as exc:
            logging.getLogger("queen_archive").exception("Background task failed")
            self.error.emit(str(exc))
