"""Maintenance fault injection ONLY inside a fresh browser acceptance database."""
import os
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
url=os.environ.get("VOYAURA_DATABASE_URL","")
if not os.environ.get("VOYAURA_E2E_TOKEN") or not url.startswith("sqlite:///"):raise RuntimeError("Test environment required")
path=Path(url.removeprefix("sqlite:///")).resolve()
if not path.is_relative_to((ROOT/".local").resolve()) or not path.parent.name.startswith("e2e-"):raise RuntimeError("Cannot operate on personal or non-browser database")
sys.path.insert(0,str(ROOT/"api"))
from app.database import SessionLocal
from app.maintenance import begin_drain,finish_pause,resume

with SessionLocal() as db:
    if sys.argv[1]=="pause":
        begin_drain(db)
        if any(finish_pause(db).values()):raise RuntimeError("Fixture work still in progress")
    elif sys.argv[1]=="resume":resume(db)
    else:raise RuntimeError("Only pause/resume supported")
