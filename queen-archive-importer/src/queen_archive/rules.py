from __future__ import annotations

import re
import string
import unicodedata
from pathlib import Path, PureWindowsPath

from .config import ALL_FIELDS, Settings
from .duplicates import detect
from .metadata import validate_changes
from .models import FileRecord, Operation, Plan
from .security import inside, path_key, root_path

FIELDS = set(ALL_FIELDS) | {"year", "stem", "ext", "kind", "filename"}
NUMBERS = {"track", "disc", "year", "tracktotal", "disctotal"}
RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", re.I)
INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class TemplateError(ValueError):
    pass


def component_length(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def truncate(value: str, settings: Settings, suffix: str = "") -> str:
    result = ""
    units, size = component_length(suffix), len(suffix.encode("utf-8"))
    for char in value:
        units += component_length(char)
        size += len(char.encode("utf-8"))
        if units > settings.max_component or size > 255:
            break
        result += char
    result = result.rstrip(" .") + suffix
    if not result or result in {".", ".."}:
        raise TemplateError("Компонентът не се побира в лимита")
    return result


def validate_destination(path: Path, root: Path, settings: Settings) -> None:
    resolved = inside(path, root)
    for part in resolved.relative_to(root.resolve(strict=False)).parts:
        if (
            INVALID.search(part)
            or RESERVED.match(part)
            or part.rstrip(" .") != part
            or component_length(part) > settings.max_component
            or len(part.encode("utf-8")) > 255
        ):
            raise TemplateError(f"Небезопасен или твърде дълъг компонент: {part}")
    if component_length(str(resolved)) > settings.max_path:
        raise TemplateError("Пътят надвишава настроения лимит; скъсете шаблона")


def sanitize(value: str, settings: Settings, *, limit: bool = True) -> str:
    value = unicodedata.normalize("NFC", value)
    value = INVALID.sub(settings.replacement, value).strip().rstrip(" .")
    value = (
        value.lower() if settings.case == "lower" else value.upper() if settings.case == "upper" else value
    )
    if not value or value in {".", ".."}:
        raise TemplateError("Празен или небезопасен компонент на пътя")
    if RESERVED.match(value):
        value = "_" + value
    return truncate(value, settings) if limit else value


def _segment(template: str, values: dict[str, str], settings: Settings) -> str:
    parts: list[str] = []
    try:
        fields = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise TemplateError(str(exc)) from exc
    for literal, field, spec, conversion in fields:
        parts.append(literal)
        if field is None:
            continue
        if field not in FIELDS or conversion:
            raise TemplateError(f"Непознато/небезопасно поле: {field}")
        value = values.get(field, "")
        if value == "" and field == "ext":
            continue
        if value == "":
            raise KeyError(field)
        if spec:
            if field not in NUMBERS or not re.fullmatch(r"0?[1-6]?d", spec):
                raise TemplateError(f"Неподдържано форматиране: {field}:{spec}")
            if not value.isdecimal():
                raise TemplateError(f"{field} не е число: {value}")
            value = format(int(value), spec)
        parts.append(sanitize(value, settings, limit=False))
    return "".join(parts)


def render(template: str, values: dict[str, str], settings: Settings) -> str:
    if len(template) > 2048 or "[[" in template or "]]" in template:
        raise TemplateError("Невалиден или твърде дълъг шаблон")

    def optional(match: re.Match[str]) -> str:
        try:
            return _segment(match.group(1), values, settings)
        except KeyError:
            return ""

    try:
        # Expand optional groups separately; escaped braces are not re-parsed.
        pieces = re.split(r"(\[[^\[\]]*\])", template)
        return "".join(
            optional(re.fullmatch(r"\[([^\[\]]*)\]", p))
            if p.startswith("[") and p.endswith("]")
            else _segment(p, values, settings)
            for p in pieces
        )
    except KeyError as exc:
        raise TemplateError(f"Липсва задължително поле: {exc.args[0]}") from exc


def paths(record: FileRecord, metadata: dict[str, str], settings: Settings) -> Path:
    source = Path(record.source)
    values = {
        **metadata,
        "stem": source.stem,
        "filename": source.name,
        "ext": source.suffix.lstrip("."),
        "kind": record.kind,
    }
    date = metadata.get("date", "")
    if re.match(r"^\d{4}(?:$|[-/])", date):
        values["year"] = date[:4]
    audio = record.kind == "audio"
    name_template = settings.filename_template if audio else settings.generic_filename_template
    name = render(name_template, values, settings)
    if "/" in name or "\\" in name:
        raise TemplateError("Шаблонът за име не може да съдържа директории")
    name = sanitize(name, settings, limit=False)
    ext = source.suffix
    if ext and not name.casefold().endswith(ext.casefold()):
        raise TemplateError("Шаблонът трябва да запази разширението чрез {ext}")
    name = truncate(name[: -len(ext)], settings, name[-len(ext) :]) if ext else truncate(name, settings)
    if settings.mode == "metadata":
        return source
    if settings.mode == "rename":
        return source.with_name(name)
    template = settings.folder_template if audio else settings.generic_folder_template
    directory = render(template.replace("\\", "/"), values, settings)
    if directory.startswith("/") or PureWindowsPath(directory).is_absolute() or ":" in directory:
        raise TemplateError("Шаблонът за папки трябва да е относителен")
    parts = [p for p in directory.split("/") if p]
    if any(p in {".", ".."} for p in parts):
        raise TemplateError("Не се допуска обхождане чрез '.' или '..'")
    return Path(settings.destination).absolute().joinpath(*(sanitize(p, settings) for p in parts), name)


def _exists_casefold(path: Path) -> bool:
    if path.exists():
        return True
    # On case-sensitive test systems also prevent Windows-equivalent collisions.
    if path.parent.is_dir():
        return any(path_key(p) == path_key(path) for p in path.parent.iterdir())
    return False


def build_plan(
    records: list[FileRecord],
    settings: Settings,
    edits: dict[str, dict[str, str]] | None = None,
    destinations: dict[str, str] | None = None,
    archive: list[FileRecord] | None = None,
    scan_warnings: list[str] | None = None,
) -> Plan:
    """True dry run: no database writes, mkdir, file writes, or mutation of files."""
    settings.validate()
    source_root = root_path(settings.source, must_exist=True)
    destination_root = (
        source_root if settings.mode in {"rename", "metadata"} else root_path(settings.destination)
    )
    detect(records, archive)
    operations: list[Operation] = []
    reserved: set[str] = set()
    source_keys = {path_key(Path(r.source)) for r in records}
    for record in records:
        metadata = dict(record.metadata)
        provenance = dict(record.provenance)
        manual = (edits or {}).get(record.id, {})
        if set(manual) - set(ALL_FIELDS):
            raise ValueError("Непознато поле в редакциите")
        metadata.update(manual)
        provenance.update({k: "manual" for k in manual})
        if settings.normalization:
            for field, value in list(metadata.items()):
                normalized = unicodedata.normalize("NFC", value).strip()
                if normalized != value and field not in manual:
                    provenance[field] = "normalized"
                metadata[field] = normalized
        changes = (
            {
                k: metadata.get(k, "")
                for k in settings.metadata_fields
                if metadata.get(k, "") != record.metadata.get(k, "")
            }
            if settings.write_metadata
            else {}
        )
        op = Operation(
            record,
            "",
            settings.mode,
            changes=changes,
            metadata=metadata,
            provenance=provenance,
            warnings=list(record.warnings),
            errors=list(record.errors),
        )
        try:
            inside(Path(record.source), source_root)
            if not record.sha256:
                raise ValueError("Липсва SHA-256; повторете сканирането")
            if changes:
                if record.kind != "audio":
                    raise ValueError("Запис на тагове се поддържа само за аудио")
                validate_changes(changes)
            # In-place metadata editing does not depend on any filename fields.
            target = Path(record.source) if settings.mode == "metadata" else paths(record, metadata, settings)
            if (destinations or {}).get(record.id):
                if settings.mode == "metadata":
                    raise ValueError("Режим само тагове не допуска различен път")
                target = Path(destinations[record.id]).absolute()
                if target.suffix.casefold() != Path(record.source).suffix.casefold():
                    raise ValueError("Ръчният път трябва да запази разширението")
            target = inside(target, destination_root)
            validate_destination(target, destination_root, settings)
            op.destination = str(target)
            same = path_key(target) == path_key(Path(record.source))
            if settings.mode == "rename" and target.parent != Path(record.source).parent:
                raise ValueError("Преименуването трябва да остане в същата директория")
            if settings.mode == "rename" and same and str(target) != str(Path(record.source)):
                raise ValueError("Преименуване само на регистъра е отложено; използвайте междинно име")
            if same and settings.mode == "copy":
                raise ValueError("Копието съвпада с оригинала")
            conflict = (
                not same and (_exists_casefold(target) or path_key(target) in source_keys)
            ) or path_key(target) in reserved
            if conflict:
                if settings.collision_policy == "skip":
                    op.state = "skipped"
                    op.warnings.append("Конфликт на име — пропуснат")
                elif settings.collision_policy == "unique" and not same:
                    number = 2
                    original = target
                    while (
                        _exists_casefold(target)
                        or path_key(target) in reserved
                        or path_key(target) in source_keys
                    ):
                        target = original.with_name(f"{original.stem} ({number}){original.suffix}")
                        number += 1
                    validate_destination(target, destination_root, settings)
                    op.destination = str(target)
                    op.warnings.append("Генерирано уникално име заради конфликт")
                else:
                    raise ValueError("Конфликт: целта съществува или е използвана в плана")
            if record.duplicate_status != "none":
                op.warnings.extend(record.duplicates)
                if settings.duplicate_policy == "skip" and record.duplicate_status == "exact":
                    op.state = "skipped"
                elif settings.duplicate_policy == "review":
                    op.errors.append(
                        "Прегледайте дубликата; изберете изрично „запази“ или „пропусни“ и обновете плана"
                    )
            if same and not changes and settings.mode in {"rename", "move", "metadata"}:
                op.state = "skipped"
                op.warnings.append("Няма промяна")
            if op.state == "ready":
                reserved.add(path_key(target))
        except (ValueError, OSError) as exc:
            op.errors.append(str(exc))
        if op.errors:
            op.state = "blocked"
        op.selected = op.state == "ready"
        operations.append(op)
    return Plan(str(source_root), str(destination_root), operations, settings.to_dict(), scan_warnings or [])
