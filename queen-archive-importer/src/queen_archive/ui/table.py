from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor

from ..models import Operation
from .i18n import FIELD_LABELS, MODES, ORIGINS, state, tr

COLUMNS = [
    ("selected", "✓"),
    ("state", "Състояние"),
    ("original", "Оригинално име"),
    ("format", "Формат / тип"),
    ("size", "Размер MiB"),
    *[(f, FIELD_LABELS[f]) for f in ("title", "artist", "album", "date", "track", "disc", "edition")],
    ("new_name", "Предложено име"),
    ("destination", "Краен път"),
    ("duplicate", "Дубликат"),
    ("completeness", "Попълнени тагове"),
    ("changes", "Промени на тагове"),
    ("action", "Действие"),
    ("warnings", "Предупреждения / грешки"),
    ("source_path", "Текущ път"),
    ("hash", "SHA-256"),
]
EDITABLE = {f for f, _ in COLUMNS if f in FIELD_LABELS}


class ReviewModel(QAbstractTableModel):
    edited = Signal(str, str, str)

    def __init__(self, operations: list[Operation] | None = None, parent=None):
        super().__init__(parent)
        self.operations = operations or []

    def replace(self, operations: list[Operation]):
        self.beginResetModel()
        self.operations = operations
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.operations)

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return tr(COLUMNS[section][1]) if orientation == Qt.Orientation.Horizontal else section + 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        op = self.operations[index.row()]
        key = COLUMNS[index.column()][0]
        if role == Qt.ItemDataRole.CheckStateRole and key == "selected":
            return Qt.CheckState.Checked if op.selected else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.BackgroundRole:
            if key in EDITABLE and op.provenance.get(key) == "manual":
                return QColor("#e6f3ff")
            if op.state == "blocked":
                return QColor("#fff2ec")
        if role == Qt.ItemDataRole.ToolTipRole:
            if key in EDITABLE:
                return (
                    tr(ORIGINS.get(op.provenance.get(key, "missing"), "Липсва"))
                    + "\n"
                    + op.metadata.get(key, "")
                )
            return "\n".join(op.errors + op.warnings) or str(self.data(index))
        if role not in {Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole}:
            return None
        if key in EDITABLE:
            return op.metadata.get(key, "")
        values = {
            "selected": "",
            "state": state(op.state),
            "original": Path(op.record.source).name,
            "format": op.record.format or op.record.kind,
            "size": round(op.record.size / 1024**2, 2),
            "new_name": Path(op.destination).name if op.destination else "",
            "destination": op.destination,
            "duplicate": state(op.record.duplicate_status),
            "completeness": f"{sum(bool(op.metadata.get(f)) for f in ('title', 'artist', 'album', 'date', 'track'))}/5",
            "changes": "; ".join(
                f"{FIELD_LABELS[k]}: {op.record.metadata.get(k, '∅')} → {v or '∅'}"
                for k, v in op.changes.items()
            ),
            "action": tr(MODES[op.mode]),
            "warnings": "; ".join(op.errors + op.warnings),
            "source_path": op.record.source,
            "hash": op.record.sha256,
        }
        return values.get(key, "")

    def flags(self, index):
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        key = COLUMNS[index.column()][0]
        op = self.operations[index.row()]
        if key == "selected" and op.state == "ready":
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        if key in EDITABLE:
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid():
            return False
        op = self.operations[index.row()]
        key = COLUMNS[index.column()][0]
        if key == "selected" and role == Qt.ItemDataRole.CheckStateRole and op.state == "ready":
            op.selected = value == Qt.CheckState.Checked or value == Qt.CheckState.Checked.value
            self.dataChanged.emit(index, index, [role])
            return True
        if key in EDITABLE and role == Qt.ItemDataRole.EditRole:
            value = str(value)
            op.metadata[key] = value
            op.provenance[key] = "manual"
            self.edited.emit(op.record.id, key, value)
            self.dataChanged.emit(index, index)
            return True
        return False
