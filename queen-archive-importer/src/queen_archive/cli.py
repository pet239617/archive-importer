from __future__ import annotations

import argparse
import json
import signal
import sys
from dataclasses import asdict
from pathlib import Path

from .config import Settings, data_directory
from .csv_import import load_edits
from .database import Mapping, SyncService, schema
from .jobs import Control
from .models import Plan
from .organizer import Engine
from .rules import build_plan
from .runtime import InstanceLock, setup_logging
from .scanner import scan
from .storage import Journal


def dump(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Queen Archive Importer — local, review-first media ingestion"
    )
    parser.add_argument("--state-dir", type=Path, default=data_directory())
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("gui")
    preview = commands.add_parser(
        "scan", help="Read-only scan and dry-run; writes only explicitly named plan file"
    )
    preview.add_argument("--source")
    preview.add_argument("--destination")
    preview.add_argument("--mode", choices=["copy", "move", "rename", "metadata"])
    preview.add_argument("--config", type=Path)
    preview.add_argument("--metadata-csv", type=Path)
    preview.add_argument("--output", type=Path, required=True)
    apply = commands.add_parser("apply", help="Execute an already reviewed plan")
    apply.add_argument("plan", type=Path)
    apply.add_argument("--approve", action="store_true")
    history = commands.add_parser("history")
    history.add_argument("--batch")
    for name in ("recover", "rollback", "retry"):
        sub = commands.add_parser(name)
        sub.add_argument("batch")
        if name != "recover":
            sub.add_argument("--approve", action="store_true")
    inspect = commands.add_parser("db-inspect")
    inspect.add_argument("database", type=Path)
    db_preview = commands.add_parser("db-preview")
    db_preview.add_argument("batch")
    db_preview.add_argument("database", type=Path)
    db_preview.add_argument("mapping", type=Path)
    db_preview.add_argument("--output", type=Path, required=True)
    db_apply = commands.add_parser("db-apply")
    db_apply.add_argument("preview", type=Path)
    for sub in (db_apply, commands.add_parser("db-retry")):
        sub.add_argument("--enable-writes", action="store_true")
        sub.add_argument("--approve", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "gui":
            from .__main__ import main as desktop

            return desktop(["--state-dir", str(args.state_dir)])
        if args.command == "db-inspect":
            dump(schema(args.database))
            return 0
        if args.command == "scan":
            settings = (
                Settings.from_dict(json.loads(args.config.read_text(encoding="utf-8")))
                if args.config
                else Settings()
            )
            for field in ("source", "destination", "mode"):
                if getattr(args, field) is not None:
                    setattr(settings, field, getattr(args, field))
            control = Control()
            old_handler = signal.signal(signal.SIGINT, lambda *_: control.cancel())
            try:
                result = scan(settings, control)
                archive = []
                if (
                    settings.scan_archive
                    and settings.mode in {"copy", "move"}
                    and Path(settings.destination).is_dir()
                    and not result.cancelled
                ):
                    previous = scan(settings, control, archive=True)
                    archive = previous.records
                    result.warnings.extend(previous.warnings)
                    result.cancelled |= previous.cancelled
                edits = (
                    load_edits(args.metadata_csv, result.records, Path(settings.source).absolute())
                    if args.metadata_csv
                    else {}
                )
                plan = build_plan(
                    result.records, settings, edits, archive=archive, scan_warnings=result.warnings
                )
                if result.cancelled:
                    for op in plan.operations:
                        op.selected, op.state = False, "blocked"
                        op.errors.append("Частично сканиране; сканирайте отново")
                # Do not overwrite media, an existing plan, or an existing CSV.
                with args.output.open("x", encoding="utf-8") as stream:
                    json.dump(plan.to_dict(), stream, ensure_ascii=False, indent=2)
                dump(
                    {
                        "plan": str(args.output),
                        "scanned": len(plan.operations),
                        "ready": sum(o.state == "ready" for o in plan.operations),
                        "cancelled": result.cancelled,
                    }
                )
                return 2 if result.cancelled else 0
            finally:
                signal.signal(signal.SIGINT, old_handler)
        with InstanceLock(args.state_dir):
            setup_logging(args.state_dir)
            journal = Journal(args.state_dir / "journal.sqlite3")
            control = Control()
            old_handler = signal.signal(signal.SIGINT, lambda *_: control.cancel())
            try:
                engine = Engine(journal, control)
                if args.command == "apply":
                    plan = Plan.from_dict(json.loads(args.plan.read_text(encoding="utf-8")))
                    result = engine.execute(plan, approved=args.approve)
                    dump(asdict(result))
                    return 2 if result.failed or result.cancelled else 0
                if args.command == "history":
                    dump(journal.operations(args.batch) if args.batch else journal.batches())
                elif args.command == "recover":
                    dump(engine.recover(args.batch))
                elif args.command == "rollback":
                    dump(engine.rollback(args.batch, approved=args.approve))
                    return (
                        2
                        if any(r["state"] == "rollback_blocked" for r in journal.operations(args.batch))
                        else 0
                    )
                elif args.command == "retry":
                    result = engine.retry(args.batch, approved=args.approve)
                    dump(asdict(result))
                    return 2 if result.failed or result.cancelled else 0
                elif args.command == "db-preview":
                    mapping = Mapping(**json.loads(args.mapping.read_text(encoding="utf-8")))
                    result = SyncService(journal, control).preview(args.batch, args.database, mapping)
                    with args.output.open("x", encoding="utf-8") as stream:
                        json.dump(result, stream, ensure_ascii=False, indent=2)
                    dump({"preview": str(args.output), "operations": len(result)})
                elif args.command in {"db-apply", "db-retry"}:
                    service = SyncService(journal, control)
                    dump(
                        service.apply(
                            json.loads(args.preview.read_text(encoding="utf-8")),
                            enabled=args.enable_writes,
                            approved=args.approve,
                        )
                        if args.command == "db-apply"
                        else service.retry(enabled=args.enable_writes, approved=args.approve)
                    )
                    return 2 if any(r["status"] == "failed" for r in service.history()) else 0
            finally:
                signal.signal(signal.SIGINT, old_handler)
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
