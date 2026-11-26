import json
import subprocess
import sys
from pathlib import Path

import pytest

from queen_archive.hashing import sha256_file
from queen_archive.organizer import Engine
from queen_archive.rules import build_plan
from queen_archive.scanner import scan
from queen_archive.storage import Journal


@pytest.mark.parametrize("stop", ["staged", "published", "source_removed"])
def test_real_process_death_and_recovery(workspace, tmp_path, stop):
    source, dest, settings, journal = workspace
    file = source / "original.txt"
    file.write_text("synthetic original bytes")
    settings.mode = "move"
    plan = build_plan(scan(settings).records, settings)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
    script = """
import json,os,sys
from pathlib import Path
from queen_archive.models import Plan
from queen_archive.organizer import Engine
from queen_archive.storage import Journal
plan=Plan.from_dict(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
journal=Journal(Path(sys.argv[2]))
stop=sys.argv[3]
original_update=Journal.update
def update(self,op_id,state,**fields):
    original_update(self,op_id,state,**fields)
    if state==stop:
        os._exit(97)
Journal.update=update
original_unlink=Path.unlink
def unlink(self,*args,**kwargs):
    original_unlink(self,*args,**kwargs)
    if str(self)==plan.operations[0].record.source and stop=="source_removed":
        os._exit(97)
Path.unlink=unlink
Engine(journal).execute(plan,approved=True)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(plan_file), str(journal.path), stop],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 97, result.stderr
    restarted = Journal(journal.path)
    Engine(restarted).recover(plan.id)
    row = restarted.operations(plan.id)[0]
    if stop == "staged":
        assert row["state"] == "interrupted" and file.exists()
        assert Engine(restarted).retry(plan.id, approved=True).completed == 1
    elif stop == "published":
        assert row["state"] == "needs_review" and file.exists()
    else:
        assert row["state"] == "completed" and not file.exists()
    assert not list(dest.rglob(".qai-*.tmp"))
    Engine(restarted).rollback(plan.id, approved=True)
    assert file.exists() and sha256_file(file) == plan.operations[0].record.sha256
    assert not Path(plan.operations[0].destination).exists()


def test_interrupted_rollback_is_not_retried_as_an_import(workspace):
    source, dest, settings, journal = workspace
    file = source / "file.txt"
    file.write_text("original")
    settings.mode = "move"
    plan = build_plan(scan(settings).records, settings)
    Engine(journal).execute(plan, approved=True)
    op = plan.operations[0]
    journal.update(op.id, "rolling_back")
    Engine(journal).recover(plan.id)
    assert journal.operations(plan.id)[0]["state"] == "rollback_blocked"
    with pytest.raises(ValueError, match="Няма избрани"):
        Engine(journal).retry(plan.id, approved=True)
    Engine(journal).rollback(plan.id, approved=True)
    assert file.read_text() == "original"
