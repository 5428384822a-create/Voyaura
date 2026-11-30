"""Collect private readiness + backlog and append local alerts; sends no external messages."""

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values
from operator_client import add_account_arguments, operator_client

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".local/api.env")
    parser.add_argument(
        "--output", type=Path, default=ROOT / ".local/operations-alerts.jsonl"
    )
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument("--interval", type=int, default=10)
    add_account_arguments(parser)
    args = parser.parse_args()
    if not 1 <= args.samples <= 360 or not 1 <= args.interval <= 60:
        parser.error("Bound samples and interval")
    profile = dotenv_values(args.env_file)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with operator_client(
        profile, username=args.username, password_file=args.password_file
    ) as client:
        for index in range(args.samples):
            row = {"at": datetime.now(UTC).isoformat()}
            try:
                for name in ["readiness", "operations"]:
                    response = client.get("system/" + name)
                    response.raise_for_status()
                    data = response.json()
                    if name == "readiness":
                        row.update(
                            {
                                "status": data["status"],
                                "checks": data["checks"],
                                "maintenance_mode": data["maintenance_mode"],
                            }
                        )
                    else:
                        row.update({"counts": data["counts"], "alerts": data["alerts"]})
            except (OSError, ValueError, KeyError, httpx.HTTPError):
                row = {
                    "at": row["at"],
                    "status": "unreachable",
                    "alerts": [{"code": "API_OR_DEPENDENCY_UNAVAILABLE"}],
                }
            if args.output.exists() and args.output.stat().st_size > 2 * 1024 * 1024:
                rotated = args.output.with_suffix(".previous.jsonl")
                rotated.unlink(missing_ok=True)
                args.output.replace(rotated)
            with args.output.open("a", encoding="utf-8") as output:
                output.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(json.dumps(row, ensure_ascii=False), flush=True)
            if index + 1 < args.samples:
                time.sleep(args.interval)


if __name__ == "__main__":
    main()
