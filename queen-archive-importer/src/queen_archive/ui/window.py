from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QSortFilterProxyModel, Qt, QTimer, Slot
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..config import ALL_FIELDS, PRESETS, STANDARD_FIELDS, Settings
from ..csv_import import load_edits
from ..database import PROPERTIES, Mapping, SyncService, schema
from ..models import Plan
from ..organizer import Engine, Result
from ..rules import build_plan
from ..scanner import scan
from ..storage import Journal
from .i18n import FIELD_LABELS, MODES, ORIGINS, state, tr
from .table import ReviewModel
from .worker import Task

STYLE = """
QMainWindow, QWidget#main { background:#f3f5f8; color:#1c2b3c; }
QWidget { font-family:'Segoe UI',sans-serif; font-size:13px; }
QFrame#sidebar { background:#142537; color:#ecf1f6; }
QLabel#brand { color:#ffffff; font-size:24px; font-weight:700; padding:14px 8px; }
QLabel#muted { color:#a4b6c8; padding:4px 8px; }
QListWidget#nav { background:transparent; border:0; color:#c6d4e1; outline:0; }
QListWidget#nav::item { padding:14px 10px; margin:3px 0; border-radius:5px; }
QListWidget#nav::item:selected { background:#2b455e; color:white; }
QLabel#heading { font-size:26px; font-weight:700; }
QLabel#subheading { color:#607183; padding:3px 0 10px 0; }
QFrame#card { background:white; border:1px solid #dde4ec; border-radius:8px; }
QLabel#metric { font-size:29px; font-weight:700; color:#17667b; }
QLineEdit,QComboBox,QSpinBox,QPlainTextEdit { background:white; border:1px solid #cbd5df; border-radius:4px; padding:6px; color:#182c3e; }
QPushButton { background:white; border:1px solid #c5d0dc; border-radius:5px; padding:8px 12px; color:#213d56; }
QPushButton:hover { background:#e7eef5; }
QPushButton#primary { background:#176b7e; color:white; border:1px solid #176b7e; font-weight:600; }
QPushButton#primary:hover { background:#125666; }
QPushButton:disabled { color:#8995a2; background:#e6ebf0; border-color:#d6dce3; }
QPushButton#primary:disabled { color:#8995a2; background:#e6ebf0; border-color:#d6dce3; }
QTableView,QTableWidget { background:white; alternate-background-color:#f7f9fb; border:1px solid #d4dde7; gridline-color:#e8edf2; selection-background-color:#cde8ef; selection-color:#142537; }
QHeaderView::section { background:#eaf0f5; color:#354e64; border:0; border-right:1px solid #d8e1e9; padding:9px 7px; font-weight:600; }
QProgressBar { border:1px solid #d0dce5; border-radius:4px; background:white; text-align:center; min-height:18px; }
QProgressBar::chunk { background:#27859a; }
QLabel#notice { background:#e9f3f5; color:#285766; border-radius:5px; padding:10px; }
"""


def button(text: str, slot: Callable, primary: bool = False) -> QPushButton:
    obj = QPushButton(tr(text))
    if primary:
        obj.setObjectName("primary")
    obj.clicked.connect(slot)
    return obj


def label(text: str, name: str = "") -> QLabel:
    obj = QLabel(tr(text))
    if name:
        obj.setObjectName(name)
    obj.setWordWrap(True)
    return obj


def table(headers: list[str]) -> QTableWidget:
    obj = QTableWidget(0, len(headers))
    obj.setHorizontalHeaderLabels([tr(h) for h in headers])
    obj.setAlternatingRowColors(True)
    obj.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    obj.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    obj.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    obj.horizontalHeader().setStretchLastSection(True)
    obj.verticalHeader().setVisible(False)
    return obj


def fill_table(obj: QTableWidget, rows: list[list[str]]):
    obj.setRowCount(len(rows))
    for r, values in enumerate(rows):
        for c, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            obj.setItem(r, c, item)


class Window(QMainWindow):
    def __init__(self, journal: Journal):
        super().__init__()
        self.journal = journal
        self.settings = Settings.from_dict(journal.setting("settings", {}))
        self.plan: Plan | None = None
        self.records = []
        self.archive_records = []
        self.edits: dict[str, dict[str, str]] = {}
        self.destinations: dict[str, str] = {}
        self.scan_settings: Settings | None = None
        self.partial = False
        self.valid_plan = False
        self.worker: Task | None = None
        self._done: Callable | None = None
        self._closing = False
        self._loading = True
        self.db_schema = {}
        self.db_preview: list[dict] = []
        self.setWindowTitle("Queen Archive Importer · 0.1.0")
        self.resize(1440, 900)
        self.setMinimumSize(1050, 680)
        self.setStyleSheet(STYLE)
        main = QWidget()
        main.setObjectName("main")
        outer = QHBoxLayout(main)
        outer.setContentsMargins(0, 0, 0, 0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(235)
        side = QVBoxLayout(sidebar)
        side.addWidget(label("QUEEN\nARCHIVE", "brand"))
        side.addWidget(label("IMPORTER / 0.1", "muted"))
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.addItems(
            [
                tr(s)
                for s in (
                    "Обзор",
                    "Импорт и преглед",
                    "Правила и профили",
                    "История и възстановяване",
                    "Външен SQLite каталог",
                )
            ]
        )
        side.addWidget(self.nav)
        side.addWidget(label("Локална обработка\nБез онлайн търсене", "muted"))
        outer.addWidget(sidebar)
        body = QVBoxLayout()
        body.setContentsMargins(22, 18, 22, 15)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._dashboard())
        self.pages.addWidget(self._workspace())
        self.pages.addWidget(self._rules())
        self.pages.addWidget(self._history())
        self.pages.addWidget(self._database())
        body.addWidget(self.pages, 1)
        self.status = label("Готово. Изберете входна директория и създайте план.")
        body.addWidget(self.status)
        footer = QHBoxLayout()
        self.overall = QProgressBar()
        self.overall.setFormat(tr("Общо %p%"))
        self.file_progress = QProgressBar()
        self.file_progress.setFormat(tr("Файл %p%"))
        self.pause_btn = button("Пауза", self._pause)
        self.cancel_btn = button("Отмени задачата", self._cancel)
        self.pause_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        footer.addWidget(self.overall, 2)
        footer.addWidget(self.file_progress, 2)
        footer.addWidget(self.pause_btn)
        footer.addWidget(self.cancel_btn)
        body.addLayout(footer)
        outer.addLayout(body, 1)
        self.setCentralWidget(main)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(0)
        self._load_settings(self.settings)
        self._loading = False
        self.refresh_history()
        self.refresh_dashboard()

    def _page(self, heading: str, subtitle: str):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(label(heading, "heading"))
        layout.addWidget(label(subtitle, "subheading"))
        return page, layout

    def _dashboard(self):
        page, layout = self._page(
            "Вашият архив, под контрол", "Сканиране → преглед → одобрение → проверен импорт"
        )
        grid = QGridLayout()
        self.metrics = {}
        for i, (key, title) in enumerate(
            (
                ("scanned", "Сканирани файлове"),
                ("ready", "Готови за импорт"),
                ("attention", "За преглед"),
                ("duplicates", "Възможни / точни дубликати"),
                ("completed", "Завършени операции"),
                ("pending", "Грешки / незавършени"),
            )
        ):
            card = QFrame()
            card.setObjectName("card")
            card_layout = QVBoxLayout(card)
            value = label("0", "metric")
            self.metrics[key] = value
            card_layout.addWidget(value)
            card_layout.addWidget(label(title))
            grid.addWidget(card, i // 3, i % 3)
        layout.addLayout(grid)
        layout.addWidget(
            label(
                "Новите файлове първо се разглеждат в таблицата. Изпълнението е отделна, изрично одобрена стъпка.",
                "notice",
            )
        )
        layout.addWidget(button("Отвори работното пространство", lambda: self.nav.setCurrentRow(1), True))
        layout.addWidget(label("Последни сесии"))
        self.recent = table(["Сесия", "Създадена (UTC)", "Състояние"])
        self.recent.setColumnWidth(0, 210)
        self.recent.setColumnWidth(1, 190)
        layout.addWidget(self.recent, 1)
        return page

    def _workspace(self):
        page, layout = self._page(
            "Импорт и преглед", "Сканирането и прегледът не променят медийните файлове или архивните папки."
        )
        self.input_box = QWidget()
        form = QFormLayout(self.input_box)
        form.setContentsMargins(0, 0, 0, 0)
        self.source = QLineEdit()
        self.destination = QLineEdit()
        for title, field in (("Входна директория", self.source), ("Корен на архива", self.destination)):
            row = QHBoxLayout()
            row.addWidget(field, 1)
            row.addWidget(button("Избери…", lambda _, obj=field: self._browse_directory(obj)))
            form.addRow(tr(title), row)
            field.textChanged.connect(self._invalidate)
        row = QHBoxLayout()
        self.recursive = QCheckBox(tr("Включи подпапките"))
        self.recursive.toggled.connect(self._invalidate)
        self.mode = QComboBox()
        for key, value in MODES.items():
            self.mode.addItem(tr(value), key)
        self.mode.currentIndexChanged.connect(self._invalidate)
        row.addWidget(self.recursive)
        row.addStretch()
        row.addWidget(label("Режим:"))
        row.addWidget(self.mode, 1)
        form.addRow(row)
        layout.addWidget(self.input_box)
        toolbar = QHBoxLayout()
        self.scan_btn = button("1 · Сканирай", self.start_scan, True)
        self.preview_btn = button("2 · Обнови прегледа (dry run)", self.replan)
        self.execute_btn = button("3 · Одобри и изпълни…", self.approve, True)
        self.execute_btn.setEnabled(False)
        toolbar.addWidget(self.scan_btn)
        toolbar.addWidget(self.preview_btn)
        toolbar.addStretch()
        toolbar.addWidget(self.execute_btn)
        layout.addLayout(toolbar)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Филтър по текст във всички колони…"))
        filters.addWidget(self.search, 1)
        self.select_btn = button("Избери видимите", lambda: self.select_visible(True))
        self.none_btn = button("Изчисти избора", lambda: self.select_visible(False))
        self.bulk_btn = button("Обща редакция…", self.bulk_edit)
        self.detail_btn = button("Подробности…", self.details)
        for obj in (self.select_btn, self.none_btn, self.bulk_btn, self.detail_btn):
            filters.addWidget(obj)
        layout.addLayout(filters)
        self.model = ReviewModel(parent=self)
        self.model.edited.connect(self._metadata_edited)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.search.textChanged.connect(self.proxy.setFilterFixedString)
        self.review = QTableView()
        self.review.setModel(self.proxy)
        self.review.setSortingEnabled(True)
        self.review.setAlternatingRowColors(True)
        self.review.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.review.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.review.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.review.verticalHeader().setVisible(False)
        self.review.setColumnWidth(0, 40)
        self.review.setColumnWidth(1, 110)
        self.review.setColumnWidth(2, 210)
        for column in (5, 6, 7, 12):
            self.review.setColumnWidth(column, 180)
        self.review.setColumnWidth(13, 340)
        self.review.setColumnWidth(18, 440)
        layout.addWidget(self.review, 1)
        self.plan_notice = label(
            "Няма план. Синьо поле = ръчна стойност; оранжев ред = необходим преглед.", "notice"
        )
        layout.addWidget(self.plan_notice)
        lower = QHBoxLayout()
        self.export_btn = button("Експорт на плана (JSON)…", self.export_plan)
        lower.addWidget(self.export_btn)
        self.csv_btn = button("CSV метаданни…", self.import_csv)
        lower.addWidget(self.csv_btn)
        lower.addStretch()
        lower.addWidget(label("Редактирайте таговете с двоен клик. След редакция обновете прегледа."))
        layout.addLayout(lower)
        return page

    def _rules(self):
        page, layout = self._page(
            "Правила и профили",
            "Шаблоните се прилагат върху известни данни. Липсващите задължителни полета блокират реда.",
        )
        top = QHBoxLayout()
        self.preset = QComboBox()
        self.preset.addItems(list(PRESETS) + list(self.journal.presets()))
        top.addWidget(self.preset, 1)
        top.addWidget(button("Зареди профил", self.load_preset))
        top.addWidget(button("Запази като профил…", self.save_preset))
        layout.addLayout(top)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        form = QFormLayout(inner)
        self.filename_template = QLineEdit()
        self.folder_template = QLineEdit()
        self.generic_filename_template = QLineEdit()
        self.generic_folder_template = QLineEdit()
        self.extensions = QLineEdit()
        self.exclusions = QLineEdit()
        for title, obj in (
            ("Аудио: име", self.filename_template),
            ("Аудио: папки", self.folder_template),
            ("Други файлове: име", self.generic_filename_template),
            ("Други файлове: папки", self.generic_folder_template),
            ("Разширения (със запетая; празно = всички)", self.extensions),
            ("Изключения / glob (със запетая)", self.exclusions),
        ):
            form.addRow(tr(title), obj)
            obj.textChanged.connect(self._invalidate)
        help_text = label(
            "Полета: {artist}, {album}, {year}, {title}, {track:02d}, {disc:02d}, {edition}, {collection}, {concert_date}, {venue}, {stem}, {ext}, {kind}.\nНезадължителна част: [{year} - ]. Разширението трябва да се запази.\nПримерите не са каталог с факти и трябва да се адаптират към вашия архив.",
            "notice",
        )
        form.addRow(help_text)
        self.duplicate_policy = QComboBox()
        for text, value in (
            ("Изисквай преглед", "review"),
            ("Пропусни точните; запази възможните", "skip"),
            ("Запази всички — изрично решение", "retain"),
        ):
            self.duplicate_policy.addItem(tr(text), value)
        self.collision_policy = QComboBox()
        for text, value in (
            ("Изисквай ръчно решение", "review"),
            ("Пропусни конфликтите", "skip"),
            ("Създай уникално име (2), (3)…", "unique"),
        ):
            self.collision_policy.addItem(tr(text), value)
        self.case = QComboBox()
        for text, value in (
            ("Запази регистъра", "preserve"),
            ("Малки букви", "lower"),
            ("Главни букви", "upper"),
        ):
            self.case.addItem(tr(text), value)
        self.max_component, self.max_path = QSpinBox(), QSpinBox()
        self.max_component.setRange(32, 240)
        self.max_path.setRange(64, 32700)
        for title, obj in (
            ("Дубликати", self.duplicate_policy),
            ("Конфликти", self.collision_policy),
            ("Имена: регистър", self.case),
            ("Максимум символи в компонент", self.max_component),
            ("Максимум символи в пътя", self.max_path),
        ):
            form.addRow(tr(title), obj)
            (obj.currentIndexChanged if isinstance(obj, QComboBox) else obj.valueChanged).connect(
                self._invalidate
            )
        self.normalization = QCheckBox(tr("Unicode NFC и премахване на крайни интервали в метаданните"))
        self.write_metadata = QCheckBox(tr("Записвай променените избрани тагове във файловете"))
        self.scan_archive = QCheckBox(tr("Сканирай и съществуващия архив за дубликати (по-бавно)"))
        for obj in (self.normalization, self.write_metadata, self.scan_archive):
            form.addRow(obj)
            obj.toggled.connect(self._invalidate)
        field_box = QWidget()
        grid = QGridLayout(field_box)
        grid.setContentsMargins(0, 0, 0, 0)
        self.tag_fields = {}
        for i, field in enumerate(STANDARD_FIELDS):
            check = QCheckBox(tr(FIELD_LABELS[field]))
            check.toggled.connect(self._invalidate)
            self.tag_fields[field] = check
            grid.addWidget(check, i // 3, i % 3)
        form.addRow(tr("Полета за запис"), field_box)
        form.addRow(
            label(
                "Резервни копия: задължителни преди подмяна на оригинал с редактирани тагове. При преместване без редакция оригиналът се възстановява от проверения резултат. Резервните копия не се изтриват автоматично.",
                "notice",
            )
        )
        form.addRow(
            label(
                "Архивните полета (турне, зала, концертна дата, колекция, източник) остават в плана и журнала. Тази версия не ги вгражда като нестандартни тагове."
            )
        )
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)
        layout.addWidget(button("Запази настройките", self.save_settings, True))
        return page

    def _history(self):
        page, layout = self._page(
            "История и възстановяване",
            "При прекъсване първо проверете състоянието. Променени от друга програма файлове се запазват за ръчен преглед.",
        )
        buttons = QGridLayout()
        self.history_refresh = button("Обнови", self.refresh_history)
        self.recover_btn = button("Провери след прекъсване", lambda: self.history_action("recover"))
        self.retry_btn = button("Повторен опит…", lambda: self.history_action("retry"))
        self.rollback_btn = button("Върни оригиналите…", lambda: self.history_action("rollback"))
        self.clear_history_btn = button("Изчисти завършена copy история…", self.clear_history)
        for index, obj in enumerate(
            (
                self.history_refresh,
                self.recover_btn,
                self.retry_btn,
                self.rollback_btn,
                self.clear_history_btn,
            )
        ):
            buttons.addWidget(obj, index // 3, index % 3)
        layout.addLayout(buttons)
        split = QSplitter(Qt.Orientation.Vertical)
        self.history_batches = table(["Сесия", "Създадена (UTC)", "Състояние", "Съобщение"])
        self.history_batches.itemSelectionChanged.connect(self._history_selected)
        self.history_ops = table(
            ["Състояние", "Източник", "Резултат", "SHA-256 на резултата", "Резервно копие", "Съобщение"]
        )
        split.addWidget(self.history_batches)
        split.addWidget(self.history_ops)
        split.setSizes([230, 400])
        layout.addWidget(split, 1)
        self.history_message = QPlainTextEdit()
        self.history_message.setReadOnly(True)
        self.history_message.setMaximumHeight(100)
        layout.addWidget(self.history_message)
        return page

    def _database(self):
        page, layout = self._page(
            "Външен SQLite каталог",
            "По избор. Файловият импорт работи самостоятелно. Тук се използват само съществуващи таблици и изричен mapping.",
        )
        self.db_config = QWidget()
        config = QVBoxLayout(self.db_config)
        config.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.db_path = QLineEdit(self.journal.setting("external_path", ""))
        self.db_path.setPlaceholderText(tr("Съществуващ SQLite файл…"))
        self.db_path.textChanged.connect(self._invalidate_db)
        self.db_path.textChanged.connect(self._forget_db_schema)
        row.addWidget(self.db_path, 1)
        row.addWidget(button("Избери…", self._browse_db))
        row.addWidget(button("1 · Прочети схемата", self.inspect_database))
        config.addLayout(row)
        choices = QHBoxLayout()
        self.db_table = QComboBox()
        self.db_table.currentTextChanged.connect(self._db_table_selected)
        self.db_key = QComboBox()
        self.db_key.currentTextChanged.connect(self._invalidate_db)
        choices.addWidget(label("Таблица:"))
        choices.addWidget(self.db_table, 1)
        choices.addWidget(label("Уникален ключ:"))
        choices.addWidget(self.db_key, 1)
        config.addLayout(choices)
        self.mapping_table = QTableWidget(0, 4)
        self.mapping_table.setHorizontalHeaderLabels(
            [tr("Колона"), tr("Тип / изисквания"), tr("Файлово поле"), tr("Константа / ID (JSON или текст)")]
        )
        self.mapping_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.mapping_table.itemChanged.connect(self._invalidate_db)
        config.addWidget(self.mapping_table)
        layout.addWidget(self.db_config, 2)
        self.db_info = label("Посочете файл. Четенето на схемата не променя каталога.", "notice")
        layout.addWidget(self.db_info)
        row = QGridLayout()
        self.db_preview_btn = button("2 · Преглед за избраната сесия от историята", self.preview_database)
        row.addWidget(self.db_preview_btn, 0, 0)
        self.db_enabled = QCheckBox(tr("Разрешавам записи във външния каталог"))
        row.addWidget(self.db_enabled, 0, 1)
        self.db_apply = button("3 · Одобри DB промените…", self.apply_database, True)
        self.db_apply.setEnabled(False)
        row.addWidget(self.db_apply, 1, 0)
        self.db_retry = button("Повтори несинхронизираните…", self.retry_database)
        row.addWidget(self.db_retry, 1, 1)
        layout.addLayout(row)
        self.db_text = QPlainTextEdit()
        self.db_text.setReadOnly(True)
        self.db_text.setPlaceholderText(
            tr("Тук ще се появят точните предложени inserts / updates. Нищо не се записва при преглед.")
        )
        layout.addWidget(self.db_text, 2)
        self.db_history = table(["Задача", "Файлова операция", "Състояние", "Грешка"])
        layout.addWidget(self.db_history, 1)
        return page

    def _load_settings(self, settings: Settings):
        previous = self._loading
        self._loading = True
        self.source.setText(settings.source)
        self.destination.setText(settings.destination)
        self.recursive.setChecked(settings.recursive)
        for field in ("mode", "duplicate_policy", "collision_policy", "case"):
            obj = getattr(self, field)
            obj.setCurrentIndex(obj.findData(getattr(settings, field)))
        for field in (
            "filename_template",
            "folder_template",
            "generic_filename_template",
            "generic_folder_template",
        ):
            getattr(self, field).setText(getattr(settings, field))
        self.extensions.setText(", ".join(settings.extensions))
        self.exclusions.setText(", ".join(settings.exclusions))
        for field in ("normalization", "write_metadata", "scan_archive"):
            getattr(self, field).setChecked(getattr(settings, field))
        self.max_component.setValue(settings.max_component)
        self.max_path.setValue(settings.max_path)
        for field, obj in self.tag_fields.items():
            obj.setChecked(field in settings.metadata_fields)
        self._loading = previous

    def collect_settings(self) -> Settings:
        values = self.settings.to_dict()
        for field in (
            "source",
            "destination",
            "filename_template",
            "folder_template",
            "generic_filename_template",
            "generic_folder_template",
        ):
            values[field] = getattr(self, field).text().strip()
        for field in ("mode", "duplicate_policy", "collision_policy", "case"):
            values[field] = getattr(self, field).currentData()
        for field in ("recursive", "normalization", "write_metadata", "scan_archive"):
            values[field] = getattr(self, field).isChecked()
        values["extensions"] = [p.strip().lstrip(".") for p in self.extensions.text().split(",") if p.strip()]
        values["exclusions"] = [p.strip() for p in self.exclusions.text().split(",") if p.strip()]
        values["max_component"], values["max_path"] = self.max_component.value(), self.max_path.value()
        values["metadata_fields"] = [f for f, obj in self.tag_fields.items() if obj.isChecked()]
        return Settings.from_dict(values)

    def _invalidate(self, *_):
        if self._loading:
            return
        self.valid_plan = False
        self.execute_btn.setEnabled(False)
        if self.plan:
            self.plan_notice.setText(
                tr("Има промяна. Обновете прегледа преди одобрение; при промяна на входа сканирайте отново.")
            )

    def _invalidate_db(self, *_):
        self.db_preview = []
        self.db_apply.setEnabled(False)

    def _forget_db_schema(self, *_):
        self.db_schema = {}
        self.db_table.clear()
        self.mapping_table.setRowCount(0)

    def _browse_directory(self, obj):
        path = QFileDialog.getExistingDirectory(self, tr("Избор на директория"), obj.text())
        if path:
            obj.setText(path)

    def _browse_db(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("Избор на каталог"),
            self.db_path.text(),
            "SQLite (*.db *.sqlite *.sqlite3);;All files (*)",
        )
        if path:
            self.db_path.setText(path)

    def save_settings(self):
        try:
            self.settings = self.collect_settings()
            self.journal.set_setting("settings", self.settings.to_dict())
            self.status.setText(tr("Настройките са запазени."))
        except Exception as exc:
            self.show_error(str(exc))

    def load_preset(self):
        try:
            name = self.preset.currentText()
            values = self.collect_settings().to_dict()
            values.update(self.journal.presets().get(name, PRESETS.get(name, {})))
            # Built-in default restores the audio templates, not directory choices.
            if name == "Албум — преглед на таговете":
                values.update(
                    filename_template=Settings().filename_template, folder_template=Settings().folder_template
                )
            self._load_settings(Settings.from_dict(values))
            self._invalidate()
            self.status.setText(tr("Профилът е зареден за преглед. Проверете директориите и правилата."))
        except Exception as exc:
            self.show_error(str(exc))

    def save_preset(self):
        name, ok = QInputDialog.getText(self, tr("Нов профил"), tr("Име:"))
        if ok and name.strip():
            try:
                self.journal.save_preset(name, self.collect_settings().to_dict())
                if self.preset.findText(name) < 0:
                    self.preset.addItem(name)
                self.preset.setCurrentText(name)
            except Exception as exc:
                self.show_error(str(exc))

    def _busy(self, value: bool):
        for obj in (
            self.input_box,
            self.pages.widget(2),
            self.review,
            self.scan_btn,
            self.preview_btn,
            self.select_btn,
            self.none_btn,
            self.bulk_btn,
            self.detail_btn,
            self.export_btn,
            self.csv_btn,
            self.recover_btn,
            self.retry_btn,
            self.rollback_btn,
            self.clear_history_btn,
            self.db_config,
            self.db_preview_btn,
            self.db_retry,
        ):
            obj.setEnabled(not value)
        self.execute_btn.setEnabled(not value and self.valid_plan)
        self.db_apply.setEnabled(not value and bool(self.db_preview))
        self.pause_btn.setEnabled(value)
        self.cancel_btn.setEnabled(value)
        self.pause_btn.setText(tr("Пауза"))
        if value:
            self.overall.setRange(0, 0)
            self.file_progress.setValue(0)
        else:
            self.overall.setRange(0, 100)
            self.overall.setValue(100)

    def run_task(self, function: Callable, done: Callable):
        if self.worker is not None:
            return
        self._done = done
        self.worker = Task(function, self)
        self.worker.result.connect(self._task_result)
        self.worker.error.connect(self.show_error)
        self.worker.progress.connect(self._progress)
        self.worker.finished.connect(self._task_finished)
        self._busy(True)
        self.worker.start()

    @Slot(object)
    def _task_result(self, value):
        if self._done:
            try:
                self._done(value)
            except Exception as exc:
                self.show_error(str(exc))

    @Slot()
    def _task_finished(self):
        worker = self.worker
        if worker:
            worker.wait()  # join native thread cleanup before destroying its wrapper
        self.worker = None
        self._done = None
        self._busy(False)
        self.refresh_history()
        self.refresh_dashboard()
        if worker:
            worker.deleteLater()
        if self._closing:
            QTimer.singleShot(0, self.close)

    @Slot(object)
    def _progress(self, event):
        phases = {
            "scan": "Сканиране",
            "hash": "SHA-256",
            "copy": "Копиране",
            "execute": "Изпълнение",
            "preflight": "Повторна проверка",
            "database": "Синхронизация на каталога",
        }
        self.status.setText(
            f"{tr(phases.get(event.phase, event.phase))} · {event.current or ''} · {event.path}"
        )
        if event.total:
            self.overall.setRange(0, event.total)
            self.overall.setValue(max(0, event.current - 1) if event.phase == "execute" else event.current)
        if event.total_bytes:
            self.file_progress.setValue(int(100 * event.done_bytes / event.total_bytes))

    def _pause(self):
        if self.worker:
            value = not self.worker.control.paused.is_set()
            self.worker.control.pause(value)
            self.pause_btn.setText(tr("Продължи" if value else "Пауза"))

    def _cancel(self):
        if self.worker:
            self.worker.control.cancel()
            self.status.setText(tr("Заявена отмяна. Текущата неделима стъпка ще завърши безопасно."))

    @Slot(str)
    def show_error(self, message: str):
        self.status.setText(message)
        QMessageBox.warning(self, tr("Необходим е преглед"), message)

    def start_scan(self):
        try:
            settings = self.collect_settings()
            self.journal.set_setting("settings", settings.to_dict())
            self.valid_plan = False
            self.edits, self.destinations = {}, {}

            def work(control, progress):
                found = scan(settings, control, progress)
                archive = []
                if (
                    settings.scan_archive
                    and settings.mode in {"copy", "move"}
                    and Path(settings.destination).is_dir()
                    and not found.cancelled
                ):
                    old = scan(settings, control, progress, archive=True)
                    archive = old.records
                    found.warnings.extend(old.warnings)
                    found.cancelled |= old.cancelled
                plan = build_plan(found.records, settings, archive=archive, scan_warnings=found.warnings)
                return found, archive, plan, settings

            self.run_task(work, self._scanned)
        except Exception as exc:
            self.show_error(str(exc))

    def _scanned(self, value):
        found, self.archive_records, plan, settings = value
        self.records = found.records
        self.scan_settings = settings
        self.settings = settings
        self.partial = found.cancelled
        self._display_plan(plan)

    def _display_plan(self, plan: Plan):
        self.plan = plan
        self.valid_plan = not self.partial
        self.model.replace(plan.operations)
        ready = sum(o.state == "ready" for o in plan.operations)
        blocked = sum(o.state == "blocked" for o in plan.operations)
        self.plan_notice.setText(
            tr(f"План: {len(plan.operations)} файла · {ready} готови · {blocked} за преглед. ")
            + (
                tr("Частично сканиране: изпълнението е блокирано.")
                if self.partial
                else tr("Нищо не е изпълнено при този преглед.")
            )
            + ("\n" + "\n".join(plan.scan_warnings[:4]) if plan.scan_warnings else "")
        )
        self.status.setText(tr("Прегледът е готов. Проверете крайните пътища, таговете и предупрежденията."))
        self.refresh_dashboard()

    def replan(self):
        if not self.records or not self.scan_settings:
            self.show_error(tr("Първо сканирайте директорията."))
            return
        try:
            settings = self.collect_settings()
            scan_fields = ["source", "recursive", "extensions", "exclusions", "scan_archive"]
            if settings.scan_archive:
                scan_fields.append("destination")
            if any(getattr(settings, f) != getattr(self.scan_settings, f) for f in scan_fields):
                raise ValueError(tr("Входът или условията за сканиране са променени. Сканирайте отново."))
            selected = {
                o.record.id: o.selected
                for o in (self.plan.operations if self.plan else [])
                if o.state == "ready"
            }
            self.valid_plan = False

            def work(control, progress):
                control.checkpoint()
                plan = build_plan(self.records, settings, self.edits, self.destinations, self.archive_records)
                for op in plan.operations:
                    if op.state == "ready" and op.record.id in selected:
                        op.selected = selected[op.record.id]
                return plan

            self.settings = settings
            self.run_task(work, self._display_plan)
        except Exception as exc:
            self.show_error(str(exc))

    def _metadata_edited(self, record_id, field, value):
        self.edits.setdefault(record_id, {})[field] = value
        self._invalidate()

    def select_visible(self, selected: bool):
        for row in range(self.proxy.rowCount()):
            index = self.proxy.mapToSource(self.proxy.index(row, 0))
            op = self.model.operations[index.row()]
            if op.state == "ready":
                self.model.setData(
                    index,
                    Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked,
                    Qt.ItemDataRole.CheckStateRole,
                )

    def selected_operations(self):
        rows = sorted({self.proxy.mapToSource(i).row() for i in self.review.selectionModel().selectedRows()})
        return [self.model.operations[r] for r in rows]

    def bulk_edit(self):
        operations = self.selected_operations()
        if not operations:
            self.show_error(tr("Маркирайте редовете за обща редакция (Ctrl / Shift)."))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Обща редакция"))
        form = QFormLayout(dialog)
        form.addRow(
            label(
                f"Редакция на {len(operations)} избрани реда. Празната стойност означава изчистване на полето."
            )
        )
        field = QComboBox()
        for key in ALL_FIELDS:
            field.addItem(tr(FIELD_LABELS[key]), key)
        value = QLineEdit()
        form.addRow(tr("Поле"), field)
        form.addRow(tr("Нова стойност"), value)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for op in operations:
                key = field.currentData()
                self._metadata_edited(op.record.id, key, value.text())
                op.metadata[key] = value.text()
                op.provenance[key] = "manual"
            self.model.replace(self.model.operations)

    def details(self):
        operations = self.selected_operations()
        if len(operations) != 1:
            self.show_error(tr("Изберете един ред за подробности."))
            return
        op = operations[0]
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Метаданни и предложен път"))
        dialog.resize(800, 740)
        layout = QVBoxLayout(dialog)
        summary = QPlainTextEdit()
        summary.setReadOnly(True)
        summary.setPlainText(
            f"{op.record.source}\nSHA-256: {op.record.sha256}\nВградени изображения: {op.record.artwork_count}\n"
            + "\n".join(op.errors + op.warnings)
        )
        summary.setMaximumHeight(140)
        layout.addWidget(summary)
        if op.record.artwork_count:
            layout.addWidget(button("Извлечи вградено изображение…", lambda: self.export_artwork(op)))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        form = QFormLayout(inner)
        editors = {}
        for key in ALL_FIELDS:
            edit = QLineEdit(op.metadata.get(key, ""))
            edit.setPlaceholderText(tr("Липсва — няма да се предполага"))
            editors[key] = edit
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(label(ORIGINS.get(op.provenance.get(key, "missing"), "Липсва")))
            form.addRow(tr(FIELD_LABELS[key]), row)
        destination = QLineEdit(self.destinations.get(op.record.id, ""))
        destination.setPlaceholderText(
            op.destination or tr("Автоматично по правилата; може да въведете абсолютен път в избрания корен")
        )
        form.addRow(tr("Ръчен краен път (по избор)"), destination)
        form.addRow(
            label(
                "Промените се добавят към плана. Записът на вградени тагове зависи от избраните полета в правилата; архивните полета остават в журнала."
            )
        )
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for key, obj in editors.items():
                if obj.text() != op.metadata.get(key, ""):
                    self._metadata_edited(op.record.id, key, obj.text())
                    op.metadata[key], op.provenance[key] = obj.text(), "manual"
            if destination.text().strip():
                self.destinations[op.record.id] = destination.text().strip()
            else:
                self.destinations.pop(op.record.id, None)
            self.model.replace(self.model.operations)
            self._invalidate()

    def confirm(self, title: str, text: str, details: str = "") -> bool:
        dialog = QMessageBox(
            QMessageBox.Icon.Question,
            tr(title),
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            self,
        )
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        dialog.setButtonText(QMessageBox.StandardButton.Yes, tr("Одобрявам"))
        dialog.setButtonText(QMessageBox.StandardButton.No, tr("Отказ"))
        if details:
            dialog.setDetailedText(details)
        return dialog.exec() == QMessageBox.StandardButton.Yes

    def approve(self):
        if not self.plan or not self.valid_plan or self.partial:
            self.show_error(tr("Създайте актуален пълен преглед."))
            return
        selected = [o for o in self.plan.operations if o.selected and o.state == "ready"]
        if not selected:
            self.show_error(tr("Няма избрани готови операции."))
            return
        changes = sum(bool(o.changes) for o in selected)
        mode = self.plan.settings["mode"]
        notes = {
            "copy": "Оригиналите остават във входната директория.",
            "move": "Оригиналите се премахват от входа след проверено публикуване на резултата.",
            "rename": "Файловете се преименуват в текущите си папки след проверка.",
            "metadata": "Оригиналите се заменят с проверени копия; създават се задължителни резервни копия.",
        }
        detail = "\n\n".join(
            f"{o.record.source}\n→ {o.destination}\nТагове: {json.dumps(o.changes, ensure_ascii=False)}\n"
            + "\n".join(o.warnings)
            for o in selected
        )
        if self.confirm(
            "Одобрение на импорта",
            tr(
                f"Режим: {MODES[mode]}\nИзбрани файлове: {len(selected)}\nФайлове с промяна на тагове: {changes}\n\n{notes[mode]}\nПрегледахте ли пътищата и промените?"
            ),
            detail,
        ):
            plan = self.plan
            self.valid_plan = False
            self.run_task(
                lambda c, p: Engine(self.journal, c, p).execute(plan, approved=True), self._executed
            )

    def _executed(self, result: Result):
        self.plan_notice.setText(
            tr(f"Сесия {result.batch_id[:12]}: {result.completed} завършени, {result.failed} грешки. ")
            + tr(
                "Отменена."
                if result.cancelled
                else "Вижте историята за всеки файл. Преди нов импорт сканирайте отново."
            )
        )
        self.status.setText(self.plan_notice.text())
        self.valid_plan = False
        self.scan_settings = None
        self.records = []
        if self.plan:
            rows = {r["id"]: r for r in self.journal.operations(result.batch_id)}
            for op in self.plan.operations:
                if op.id in rows:
                    op.state = rows[op.id]["state"]
                    op.selected = False
            self.model.replace(self.plan.operations)

    def export_plan(self):
        if not self.plan:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Експорт на прегледа"), "import-plan.json", "JSON (*.json)"
        )
        if path:
            try:
                # Export itself is an explicit user action, separate from dry run.
                with Path(path).open("x", encoding="utf-8") as stream:
                    json.dump(self.plan.to_dict(), stream, ensure_ascii=False, indent=2)
            except OSError as exc:
                self.show_error(str(exc))

    def import_csv(self):
        if not self.records or not self.scan_settings:
            self.show_error(
                tr("Първо сканирайте. CSV: path + избраните полета; празна клетка изчиства поле.")
            )
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("CSV: path + имена на полета на английски"), "", "CSV (*.csv)"
        )
        if not path:
            return

        def done(edits):
            for record_id, fields in edits.items():
                self.edits.setdefault(record_id, {}).update(fields)
            for op in self.model.operations:
                for key, value in edits.get(op.record.id, {}).items():
                    op.metadata[key], op.provenance[key] = value, "manual"
            self.model.replace(self.model.operations)
            self._invalidate()
            self.status.setText(tr(f"Заредени CSV редакции за {len(edits)} файла. Обновете прегледа."))

        self.run_task(
            lambda c, p: load_edits(Path(path), self.records, Path(self.scan_settings.source).absolute()),
            done,
        )

    def export_artwork(self, op):
        from ..metadata import extract_artwork

        def done(pictures):
            if not pictures:
                self.show_error(tr("Не е намерено изображение."))
                return
            options = [f"{i + 1} · {mime} · {len(data):,} bytes" for i, (mime, data) in enumerate(pictures)]
            selected, ok = QInputDialog.getItem(
                self, tr("Вградено изображение"), tr("Изберете:"), options, 0, False
            )
            if not ok:
                return
            mime, data = pictures[options.index(selected)]
            suffix = "png" if mime == "image/png" else "jpg" if mime == "image/jpeg" else "bin"
            path, _ = QFileDialog.getSaveFileName(self, tr("Запази с ново име"), f"cover.{suffix}")
            if path:
                with Path(path).open("xb") as stream:
                    stream.write(data)
                self.status.setText(tr("Изображението е извлечено."))

        self.run_task(lambda c, p: extract_artwork(Path(op.record.source)), done)

    def refresh_dashboard(self):
        operations = self.plan.operations if self.plan else []
        counts = self.journal.counts()
        values = {
            "scanned": len(operations),
            "ready": sum(o.state == "ready" for o in operations),
            "attention": sum(o.state == "blocked" for o in operations),
            "duplicates": sum(o.record.duplicate_status != "none" for o in operations),
            "completed": counts.get("completed", 0),
            "pending": sum(v for k, v in counts.items() if k not in {"completed", "skipped", "rolled_back"}),
        }
        for key, value in values.items():
            self.metrics[key].setText(str(value))
        fill_table(
            self.recent,
            [[r["id"][:12], r["created"][:19], state(r["status"])] for r in self.journal.batches(8)],
        )

    def refresh_history(self):
        selected = self.current_batch()
        batches = self.journal.batches()
        fill_table(
            self.history_batches,
            [[r["id"], r["created"][:19], state(r["status"]), r["error"]] for r in batches],
        )
        self.history_batches.setColumnWidth(0, 235)
        self.history_batches.setColumnWidth(1, 170)
        for i, row in enumerate(batches):
            if row["id"] == selected:
                self.history_batches.selectRow(i)
                break
        else:
            if batches:
                self.history_batches.selectRow(0)
        history = SyncService(self.journal).history()
        fill_table(
            self.db_history,
            [[r["id"][:12], r["operation_id"][:12], state(r["status"]), r["error"]] for r in history],
        )

    def current_batch(self) -> str | None:
        row = self.history_batches.currentRow()
        item = self.history_batches.item(row, 0) if row >= 0 else None
        return item.text() if item else None

    def _history_selected(self):
        batch = self.current_batch()
        rows = []
        if batch:
            for row in self.journal.operations(batch):
                op = json.loads(row["payload"])
                rows.append(
                    [
                        state(row["state"]),
                        op["record"]["source"],
                        op["destination"],
                        row["output_hash"],
                        row["backup"],
                        row["error"],
                    ]
                )
        fill_table(self.history_ops, rows)
        self.history_ops.setColumnWidth(1, 290)
        self.history_ops.setColumnWidth(2, 290)

    def history_action(self, action: str):
        batch = self.current_batch()
        if not batch:
            return
        if action in {"retry", "rollback"}:
            detail = "\n".join(
                f"{r['state']} · {json.loads(r['payload'])['record']['source']} → {json.loads(r['payload'])['destination']}"
                for r in self.journal.operations(batch)
            )
            text = (
                tr("Повторният опит обработва само непубликуваните операции с непроменен източник.")
                if action == "retry"
                else tr(
                    "Ще се възстановят оригиналите и ще се премахнат само проверени непроменени резултати. Външните DB записи остават и трябва да се прегледат отделно. Резервните копия се запазват."
                )
            )
            if not self.confirm("Потвърждение за сесия " + batch[:12], text, detail):
                return

        def work(c, p):
            engine = Engine(self.journal, c, p)
            return (
                engine.recover(batch)
                if action == "recover"
                else engine.retry(batch, approved=True)
                if action == "retry"
                else engine.rollback(batch, approved=True)
            )

        def done(result):
            self.history_message.setPlainText(
                "\n".join(result)
                if isinstance(result, list)
                else json.dumps(asdict(result), ensure_ascii=False, indent=2)
            )
            self.valid_plan = False
            self.scan_settings = None

        self.run_task(work, done)

    def clear_history(self):
        if self.confirm(
            "Изчистване на историята",
            tr(
                "Ще се изтрият само завършени сесии с копиране без резервни копия, незавършена работа или DB задачи. Медийните файлове остават; възстановяване през тези сесии повече няма да е налично."
            ),
        ):
            count = self.journal.clear_finished_history()
            self.history_message.setPlainText(tr(f"Изчистени сесии: {count}"))
            self.refresh_history()
            self.refresh_dashboard()

    def inspect_database(self):
        path = Path(self.db_path.text())
        self._invalidate_db()
        self.run_task(lambda c, p: schema(path), self._inspected_db)

    def _inspected_db(self, structure):
        self.db_schema = structure
        self.db_table.clear()
        self.db_table.addItems(list(structure))
        self.journal.set_setting("external_path", self.db_path.text())

    def _db_table_selected(self, name):
        self._invalidate_db()
        self.mapping_table.setRowCount(0)
        self.db_key.clear()
        if name not in self.db_schema:
            return
        table_info = self.db_schema[name]
        self.db_key.addItems(table_info["unique_keys"])
        columns = [c for c in table_info["columns"] if not c.get("hidden")]
        self.mapping_table.setRowCount(len(columns))
        for i, column in enumerate(columns):
            for j, value in enumerate(
                (column["name"], column["type"] + (" · NOT NULL" if column["notnull"] else ""))
            ):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.mapping_table.setItem(i, j, item)
            choice = QComboBox()
            choice.addItem("—", "")
            for property in sorted(PROPERTIES):
                choice.addItem(FIELD_LABELS.get(property, property), property)
            choice.currentIndexChanged.connect(self._invalidate_db)
            self.mapping_table.setCellWidget(i, 2, choice)
            self.mapping_table.setItem(i, 3, QTableWidgetItem(""))
        self.db_info.setText(
            tr(
                "Изберете източници за колоните. За връзка към съществуващ обект задайте неговия проверен ID като константа. Автоматично разпознаване на издания и песни не се прави."
            )
            + "\n"
            + json.dumps(
                {"triggers": table_info["triggers"], "foreign_keys": table_info["foreign_keys"]},
                ensure_ascii=False,
            )
        )
        saved = self.journal.setting("external_mapping", {})
        if saved.get("table") == name:
            self.db_key.setCurrentText(saved.get("key_column", ""))
            for row in range(self.mapping_table.rowCount()):
                col = self.mapping_table.item(row, 0).text()
                choice = self.mapping_table.cellWidget(row, 2)
                choice.setCurrentIndex(max(0, choice.findData(saved.get("columns", {}).get(col, ""))))
                if col in saved.get("constants", {}):
                    self.mapping_table.item(row, 3).setText(
                        json.dumps(saved["constants"][col], ensure_ascii=False)
                    )

    def collect_mapping(self) -> Mapping:
        columns, constants = {}, {}
        for row in range(self.mapping_table.rowCount()):
            key = self.mapping_table.item(row, 0).text()
            value = self.mapping_table.cellWidget(row, 2).currentData()
            constant = self.mapping_table.item(row, 3).text().strip()
            if value:
                columns[key] = value
            if constant:
                try:
                    constants[key] = json.loads(constant)
                except json.JSONDecodeError:
                    constants[key] = constant
        return Mapping(self.db_table.currentText(), self.db_key.currentText(), columns, constants)

    def preview_database(self):
        batch = self.current_batch()
        if not batch:
            self.show_error(tr("Първо изберете завършена файлова сесия от историята."))
            return
        mapping = self.collect_mapping()
        path = Path(self.db_path.text())

        def done(items):
            self.db_preview = items
            self.db_text.setPlainText(
                json.dumps(
                    [{k: i[k] for k in ("action", "file_path", "values", "before")} for i in items],
                    ensure_ascii=False,
                    indent=2,
                )
            )
            self.journal.set_setting("external_mapping", asdict(mapping))

        self.run_task(lambda c, p: SyncService(self.journal, c, p).preview(batch, path, mapping), done)

    def apply_database(self):
        if not self.db_preview or not self.db_enabled.isChecked():
            self.show_error(tr("Прегледайте промените и включете разрешението за DB записи."))
            return
        if self.confirm(
            "Отделно одобрение за DB записи",
            tr(f"Одобрявате ли {len(self.db_preview)} предложени inserts / updates в съществуващия каталог?"),
            self.db_text.toPlainText(),
        ):
            items = self.db_preview
            self._invalidate_db()
            self.run_task(
                lambda c, p: SyncService(self.journal, c, p).apply(items, enabled=True, approved=True),
                lambda messages: self.db_text.setPlainText("\n".join(messages)),
            )

    def retry_database(self):
        if not self.db_enabled.isChecked():
            self.show_error(tr("Включете разрешението за DB записи."))
            return
        if self.confirm(
            "Повторен опит за DB задачи",
            tr(
                "Повтарят се запазените несинхронизирани предложения. При външна промяна на файла, схемата или записа операцията ще бъде блокирана."
            ),
            json.dumps(SyncService(self.journal).history(), ensure_ascii=False, indent=2),
        ):
            self.run_task(
                lambda c, p: SyncService(self.journal, c, p).retry(enabled=True, approved=True),
                lambda messages: self.db_text.setPlainText("\n".join(messages)),
            )

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self._closing = True
            self._cancel()
            event.ignore()
            return
        try:
            self.journal.set_setting("settings", self.collect_settings().to_dict())
        except Exception:
            pass
        event.accept()
