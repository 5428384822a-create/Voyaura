"""Export/check the OpenAPI snapshot from actual FastAPI routes, without calling providers."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))
from app.main import app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = ROOT / "contracts/openapi.json"
    payload = (
        json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    if args.check:
        if not target.exists() or target.read_text(encoding="utf-8") != payload:
            raise SystemExit(
                "API contract changed: regenerate scripts/contracts.py and review the diff."
            )
        print("OpenAPI snapshot matches actual FastAPI routes.")
    else:
        target.parent.mkdir(exist_ok=True)
        target.write_text(payload, encoding="utf-8")
        print("Updated contracts/openapi.json from actual FastAPI routes.")


if __name__ == "__main__":
    main()
