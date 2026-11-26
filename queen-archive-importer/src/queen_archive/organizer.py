"""Verified, journaled file operations with conservative crash recovery.

No-clobber publication uses Windows' non-replacing rename or an atomic hard
link on POSIX. An unsupported filesystem fails safely. Cross-device moves
use copy/verify/publish/unlink.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .config import Settings
from .hashing import CHUNK, sha256_file
from .jobs import Cancelled, Control, Progress, ProgressCallback
from .metadata import audio_digest, technical_signature, validate_changes, write_tags
from .models import Operation, Plan
from .rules import _exists_casefold, validate_destination
from .security import inside, path_key, regular, root_path
from .storage import Journal


@dataclass
class Result:
    batch_id: str
    completed: int = 0
    failed: int = 0
    cancelled: bool = False
    messages: list[str] = field(default_factory=list)


def sync_directory(path: Path) -> None:
    if os.name == "nt":
        return  # os.fsync(file) is used; Windows has no portable directory fsync.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def copy_verified(
    source: Path,
    target: Path,
    expected: str,
    control: Control | None = None,
    progress: ProgressCallback | None = None,
) -> None:
    regular(source)
    digest = hashlib.sha256()
    count, size = 0, source.stat().st_size
    # 'xb' is deliberate: no stale temporary or backup file can be overwritten.
    with source.open("rb") as reader, target.open("xb") as writer:
        while True:
            if control:
                control.checkpoint()
            block = reader.read(CHUNK)
            if not block:
                break
            writer.write(block)
            digest.update(block)
            count += len(block)
            if progress:
                progress(Progress("copy", path=str(source), done_bytes=count, total_bytes=size))
        writer.flush()
        os.fsync(writer.fileno())
    if digest.hexdigest() != expected or sha256_file(target, control) != expected:
        raise OSError("SHA-256 проверката на копието е неуспешна")
    shutil.copystat(source, target, follow_symlinks=False)


def mkdir_safe(parent: Path, root: Path) -> None:
    inside(parent, root, allow_root=True)
    parent.mkdir(parents=True, exist_ok=True)
    inside(parent, root, allow_root=True)


def publish(stage: Path, target: Path, root: Path) -> None:
    inside(target, root)
    if _exists_casefold(target):
        raise FileExistsError(f"Целта вече съществува: {target}")
    try:
        if os.name == "nt":
            os.rename(stage, target)  # Windows raises FileExistsError if target exists
        else:
            os.link(stage, target, follow_symlinks=False)
    except OSError as exc:
        raise OSError(f"Безопасното публикуване не успя (POSIX изисква hard links): {exc}") from exc
    sync_directory(target.parent)


class Engine:
    def __init__(
        self, journal: Journal, control: Control | None = None, progress: ProgressCallback | None = None
    ):
        self.journal = journal
        self.control = control or Control()
        self.progress = progress

    def _source_matches(self, op: Operation, root: Path, *, cancellable: bool = True) -> None:
        path = inside(Path(op.record.source), root)
        info = regular(path)
        if (info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino) != (
            op.record.size,
            op.record.mtime_ns,
            op.record.device,
            op.record.inode,
        ):
            raise OSError(f"Източникът е променен след прегледа: {path}")
        if sha256_file(path, self.control if cancellable else None) != op.record.sha256:
            raise OSError(f"SHA-256 на източника е променен: {path}")

    def preflight(self, plan: Plan) -> list[Operation]:
        settings = Settings.from_dict(plan.settings)
        source_root = root_path(plan.source_root, must_exist=True)
        dest_root = root_path(plan.destination_root)
        if source_root != root_path(settings.source, must_exist=True):
            raise ValueError("Планът има несъответстваща входна директория")
        expected_root = (
            source_root if settings.mode in {"rename", "metadata"} else root_path(settings.destination)
        )
        if dest_root != expected_root:
            raise ValueError("Планът има несъответстваща целева директория")
        if self.journal.path.is_relative_to(source_root) or self.journal.path.is_relative_to(dest_root):
            raise ValueError("Работните папки не трябва да включват директорията на вътрешния журнал")
        chosen = [o for o in plan.operations if o.selected]
        if not chosen:
            raise ValueError("Няма избрани операции")
        targets: set[str] = set()
        sources = {path_key(Path(o.record.source)) for o in plan.operations}
        for index, op in enumerate(chosen, 1):
            self.control.checkpoint()
            if op.state != "ready" or op.errors:
                raise ValueError("Планът съдържа избрана блокирана операция")
            if op.mode != settings.mode:
                raise ValueError("Режимът е променен след прегледа")
            validate_changes(op.changes)
            if op.changes and (not settings.write_metadata or op.record.kind != "audio"):
                raise ValueError("Записът на тагове не е разрешен в този план")
            if set(op.changes) - set(settings.metadata_fields):
                raise ValueError("Тагове извън избраните полета")
            src = inside(Path(op.record.source), source_root)
            dst = inside(Path(op.destination), dest_root)
            validate_destination(dst, dest_root, settings)
            if src.suffix.casefold() != dst.suffix.casefold():
                raise ValueError("Планът променя разширението")
            if op.mode == "metadata" and src != dst:
                raise ValueError("Режим само тагове не допуска преместване")
            if op.mode == "rename" and src.parent != dst.parent:
                raise ValueError("Преименуването трябва да е в същата директория")
            same = src == dst
            if op.mode == "copy" and same:
                raise ValueError("Копието съвпада с оригинала")
            if not same and (path_key(dst) in sources or _exists_casefold(dst)):
                raise FileExistsError(f"Конфликт преди изпълнение: {dst}")
            if path_key(dst) in targets:
                raise ValueError("Две операции имат една и съща цел")
            targets.add(path_key(dst))
            self._source_matches(op, source_root)
            if self.progress:
                self.progress(Progress("preflight", index, len(chosen), str(src)))
        return chosen

    def execute(self, plan: Plan, *, approved: bool = False) -> Result:
        if not approved:
            raise PermissionError("Изисква се изрично одобрение на плана")
        chosen = self.preflight(plan)  # no archive mutation before all checks pass
        self.journal.create_batch(plan)
        return self._run(plan, chosen)

    def _run(self, plan: Plan, chosen: list[Operation]) -> Result:
        result = Result(plan.id)
        for index, op in enumerate(chosen, 1):
            try:
                self.control.checkpoint()
                if self.progress:
                    self.progress(Progress("execute", index, len(chosen), op.record.source))
                self._one(plan, op)
                result.completed += 1
            except Cancelled:
                self.journal.update(op.id, "cancelled", error="Отменено преди завършване на файла")
                result.cancelled = True
                break
            except Exception as exc:
                # Publication may already have succeeded. Recovery inspects evidence;
                # it never assumes a failed Python call means no file was created.
                self.journal.update(op.id, "failed", error=str(exc))
                result.failed += 1
                result.messages.append(f"{op.record.source}: {exc}")
        states = [r["state"] for r in self.journal.operations(plan.id)]
        status = (
            "cancelled"
            if result.cancelled
            else "completed"
            if all(s in {"completed", "skipped"} for s in states)
            else "attention"
        )
        self.journal.batch_status(plan.id, status, "\n".join(result.messages))
        return result

    def _one(self, plan: Plan, op: Operation) -> None:
        source_root, dest_root = Path(plan.source_root), Path(plan.destination_root)
        src, dst = Path(op.record.source), Path(op.destination)
        self._source_matches(op, source_root)
        mkdir_safe(dst.parent, dest_root)
        stage = dst.parent / f".qai-{op.id}.tmp"
        inside(stage, dest_root)
        if stage.exists():
            raise FileExistsError("Останал временен файл — първо изпълнете проверка за възстановяване")
        self.journal.update(op.id, "staging", temp=str(stage), error="")
        try:
            copy_verified(src, stage, op.record.sha256, self.control, self.progress)
            if op.changes:
                self.control.checkpoint()
                before = audio_digest(src, self.control)
                technical = technical_signature(src)
                write_tags(stage, op.changes)
                if audio_digest(stage, self.control) != before or technical_signature(stage) != technical:
                    raise OSError("Аудиосъдържанието е променено; записът е отхвърлен")
                with stage.open("rb") as stream:
                    os.fsync(stream.fileno())
            output_hash = sha256_file(stage, self.control)
            # Preserve pre-edit bytes whenever the original will be replaced/removed.
            if op.changes and op.mode in {"move", "rename", "metadata"}:
                backup = self.journal.path.parent / "backups" / plan.id / f"{op.id}.original"
                inside(backup, self.journal.path.parent)
                backup.parent.mkdir(parents=True, exist_ok=True)
                inside(backup, self.journal.path.parent)
                self.journal.update(op.id, "staging", backup=str(backup))
                copy_verified(src, backup, op.record.sha256, self.control)
                sync_directory(backup.parent)
            self.journal.update(op.id, "staged", output_hash=output_hash)
            self._source_matches(op, source_root)
            self.control.checkpoint()  # cancellation stops here, before commit
            self.journal.update(op.id, "publishing")
            if src == dst:
                inside(src, source_root)
                self._source_matches(op, source_root, cancellable=False)
                os.replace(stage, src)  # backed-up, verified in-place edit
                sync_directory(src.parent)
            else:
                publish(stage, dst, dest_root)
                if sha256_file(dst) != output_hash:
                    raise OSError("Проверка след публикуване не успя; източникът е запазен")
                self.journal.update(op.id, "published")
                if op.mode in {"move", "rename"}:
                    self._source_matches(op, source_root, cancellable=False)
                    self.journal.update(op.id, "source_removing")
                    src.unlink()
                    sync_directory(src.parent)
            if sha256_file(dst) != output_hash:
                raise OSError("Крайният файл не премина SHA-256 проверката")
            self.journal.update(op.id, "completed", error="")
        finally:
            # A committed output is a separate hard link; unlinking this private
            # temporary name cannot remove the published file.
            if stage.exists():
                inside(stage, dest_root)
                stage.unlink()
            # On disk-full, permission errors or process death, the journal retains
            # all completed transitions; never delete a published destination here.

    def recover(self, batch_id: str) -> list[str]:
        """Reconcile interrupted work. Retain both copies if a move was interrupted.

        Does not resume a destructive action. Unknown/changed files are untouched.
        """
        plan = self.journal.batch_plan(batch_id)
        messages: list[str] = []
        for row in self.journal.operations(batch_id):
            if row["state"] in {"skipped", "rolled_back"}:
                continue
            op = Operation.from_dict(json.loads(row["payload"]))
            try:
                self.control.checkpoint()
                src = inside(Path(op.record.source), Path(plan.source_root))
                dst = inside(Path(op.destination), Path(plan.destination_root))
                out = row["output_hash"]
                src_hash = sha256_file(src) if src.exists() else ""
                dst_hash = src_hash if dst == src else sha256_file(dst) if dst.exists() else ""
                if row["state"] in {"rolling_back", "rollback_blocked"}:
                    if src_hash == op.record.sha256 and (src == dst or not dst.exists()):
                        state, detail = "rolled_back", "Оригиналът е възстановен и проверен"
                    else:
                        state, detail = (
                            "rollback_blocked",
                            "Прекъснато възстановяване; повторете изрично „Върни оригиналите“",
                        )
                elif out and dst_hash == out:
                    if dst == src or op.mode == "copy" or not src.exists():
                        state, detail = "completed", "Публикуваният резултат е проверен"
                    else:
                        state, detail = (
                            "needs_review",
                            "Източникът и резултатът са запазени; преместването не е довършено",
                        )
                elif dst == src and src_hash == op.record.sha256:
                    state, detail = "interrupted", "Оригиналът е запазен; редакцията не е публикувана"
                elif not dst.exists() and src_hash == op.record.sha256:
                    state, detail = "interrupted", "Оригиналът е запазен; може безопасен повторен опит"
                else:
                    state, detail = (
                        "needs_review",
                        "Външна промяна или непроверим резултат; файловете са запазени",
                    )
                temp = Path(row["temp"]) if row["temp"] else None
                if temp is not None and temp.exists():
                    allowed = (
                        Path(plan.source_root)
                        if temp.is_relative_to(Path(plan.source_root))
                        else Path(plan.destination_root)
                    )
                    inside(temp, allowed)
                    if temp.name != f".qai-{op.id}.tmp":
                        raise ValueError("Неочакван временен път")
                    # Discard partial staging only if a verified original exists.
                    if src_hash == op.record.sha256 or (out and dst_hash == out and sha256_file(temp) == out):
                        temp.unlink()
                    else:
                        detail += "; временният файл е запазен за ръчен преглед"
                self.journal.update(op.id, state, error=detail)
                messages.append(f"{src.name}: {detail}")
            except Cancelled:
                raise
            except Exception as exc:
                self.journal.update(op.id, "needs_review", error=str(exc))
                messages.append(f"{op.record.source}: {exc}")
        states = [r["state"] for r in self.journal.operations(batch_id)]
        self.journal.batch_status(
            batch_id, "completed" if all(s in {"completed", "skipped"} for s in states) else "attention"
        )
        return messages

    def retry(self, batch_id: str, *, approved: bool = False) -> Result:
        if not approved:
            raise PermissionError("Одобрете повторния опит")
        self.recover(batch_id)
        plan = self.journal.batch_plan(batch_id)
        rows = {r["id"]: r for r in self.journal.operations(batch_id)}
        for op in plan.operations:
            op.selected = rows[op.id]["state"] in {"pending", "cancelled", "interrupted", "failed"}
        chosen = self.preflight(plan)
        # Delete only a verified, obsolete backup from a failed pre-commit attempt.
        for op in chosen:
            row = rows[op.id]
            if row["backup"]:
                backup = inside(Path(row["backup"]), self.journal.path.parent / "backups")
                if backup.exists():
                    if sha256_file(backup) != op.record.sha256:
                        raise OSError("Непроверим backup; повторният опит е блокиран")
                    backup.unlink()
            self.journal.update(op.id, "pending", output_hash="", backup="", error="")
        self.journal.batch_status(batch_id, "running")
        return self._run(plan, chosen)

    def rollback(self, batch_id: str, *, approved: bool = False) -> list[str]:
        if not approved:
            raise PermissionError("Одобрете възстановяването на оригиналите")
        plan = self.journal.batch_plan(batch_id)
        messages: list[str] = []
        for row in reversed(self.journal.operations(batch_id)):
            if row["state"] in {"skipped", "rolled_back", "pending", "cancelled", "interrupted"}:
                continue
            op = Operation.from_dict(json.loads(row["payload"]))
            src, dst = Path(op.record.source), Path(op.destination)
            try:
                self.control.checkpoint()
                inside(src, Path(plan.source_root))
                inside(dst, Path(plan.destination_root))
                if not row["output_hash"]:
                    raise ValueError(
                        "Няма публикуван проверим резултат; изпълнете проверка за възстановяване"
                    )
                current = sha256_file(dst) if dst.exists() else ""
                original = op.record.sha256
                if src == dst:
                    if current == original:
                        self.journal.update(op.id, "rolled_back")
                        continue
                    if current != row["output_hash"]:
                        raise OSError(
                            "Оригиналът е редактиран след импорта; автоматично възстановяване е блокирано"
                        )
                    material = inside(Path(row["backup"]), self.journal.path.parent / "backups")
                    if sha256_file(material) != original:
                        raise OSError("Невалидно резервно копие")
                    stage = src.parent / f".qai-{op.id}.tmp"
                    self.journal.update(op.id, "rolling_back", temp=str(stage))
                    copy_verified(material, stage, original, self.control)
                    if sha256_file(src) != row["output_hash"]:
                        raise OSError("Конкурентна промяна; възстановяването е блокирано")
                    os.replace(stage, src)
                    sync_directory(src.parent)
                else:
                    if current and current != row["output_hash"]:
                        raise OSError("Резултатът е променен; автоматично изтриване е блокирано")
                    src_hash = sha256_file(src) if src.exists() else ""
                    if src_hash and src_hash != original:
                        raise OSError("Мястото на оригинала е заето с различен файл")
                    if not src_hash:
                        if op.mode == "copy":
                            raise OSError("Оригиналът липсва; копието е запазено")
                        material = (
                            inside(Path(row["backup"]), self.journal.path.parent / "backups")
                            if row["backup"]
                            else dst
                        )
                        if sha256_file(material) != original:
                            raise OSError("Липсва непокътнат материал за възстановяване")
                        mkdir_safe(src.parent, Path(plan.source_root))
                        stage = src.parent / f".qai-{op.id}.tmp"
                        self.journal.update(op.id, "rolling_back", temp=str(stage))
                        copy_verified(material, stage, original, self.control)
                        publish(stage, src, Path(plan.source_root))
                        stage.unlink()
                    self.journal.update(op.id, "rolling_back")
                    if dst.exists():
                        if sha256_file(dst) != row["output_hash"]:
                            raise OSError("Резултатът е променен при възстановяване")
                        dst.unlink()
                        sync_directory(dst.parent)
                self.journal.update(op.id, "rolled_back", error="")
                current_row = next(r for r in self.journal.operations(batch_id) if r["id"] == op.id)
                if current_row["temp"]:
                    temp = Path(current_row["temp"])
                    if temp.exists() and temp.name == f".qai-{op.id}.tmp" and sha256_file(src) == original:
                        allowed = (
                            Path(plan.source_root)
                            if temp.is_relative_to(Path(plan.source_root))
                            else Path(plan.destination_root)
                        )
                        inside(temp, allowed)
                        temp.unlink()
                messages.append(f"Възстановено: {src}")
            except Cancelled:
                raise
            except Exception as exc:
                self.journal.update(op.id, "rollback_blocked", error=str(exc))
                messages.append(f"Блокирано {src}: {exc}")
        states = [r["state"] for r in self.journal.operations(batch_id)]
        self.journal.batch_status(
            batch_id,
            "rolled_back"
            if all(s in {"rolled_back", "skipped", "interrupted", "pending", "cancelled"} for s in states)
            else "attention",
        )
        return messages
