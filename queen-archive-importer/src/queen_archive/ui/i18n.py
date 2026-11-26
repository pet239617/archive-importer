"""UI strings and enum labels are kept separate from core values.

Use Qt Linguist (pyside6-lupdate/lrelease) to add complete English translations.
"""

from PySide6.QtCore import QCoreApplication


def tr(text: str) -> str:
    return QCoreApplication.translate("QueenArchive", text)


STATES = {
    "ready": "Готов",
    "blocked": "За преглед",
    "skipped": "Пропуснат",
    "pending": "Чака",
    "staging": "Подготвя копие",
    "staged": "Проверено копие",
    "publishing": "Публикува",
    "published": "Публикуван",
    "source_removing": "Завършва преместване",
    "completed": "Завършен",
    "failed": "Грешка",
    "cancelled": "Отменен",
    "interrupted": "Прекъснат",
    "needs_review": "Необходим преглед",
    "rolling_back": "Възстановява",
    "rolled_back": "Възстановен",
    "rollback_blocked": "Възстановяването е блокирано",
    "running": "Изпълнява се",
    "attention": "Има незавършена работа",
    "synced": "Синхронизиран",
    "none": "Няма",
    "exact": "Точен SHA-256",
    "potential": "Възможен",
}
FIELD_LABELS = {
    "title": "Заглавие",
    "artist": "Изпълнител",
    "albumartist": "Албумен изпълнител",
    "album": "Албум",
    "date": "Дата",
    "genre": "Жанр",
    "track": "Песен №",
    "tracktotal": "Общо песни",
    "disc": "Диск №",
    "disctotal": "Общо дискове",
    "composer": "Композитор",
    "comment": "Коментар",
    "label": "Издател",
    "catalog": "Каталожен №",
    "barcode": "Баркод",
    "media": "Носител",
    "edition": "Издание",
    "collection": "Колекция",
    "venue": "Място / зала",
    "location": "Град / държава",
    "tour": "Турне",
    "concert_date": "Концертна дата",
    "source": "Архивен източник",
}
ORIGINS = {
    "embedded": "Вграден таг",
    "manual": "Ръчно въведено",
    "normalized": "Нормализиран таг",
    "missing": "Липсва",
}
MODES = {
    "copy": "Копиране",
    "move": "Преместване",
    "rename": "Преименуване на място",
    "metadata": "Само тагове на място",
}


def state(value: str) -> str:
    return tr(STATES.get(value, value))
