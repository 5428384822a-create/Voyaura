"""Migrate and test only a dedicated localhost PostgreSQL test database."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url-file",
        type=Path,
        help="Ignored local JSON with database_url; never commit it.",
    )
    parser.add_argument("--phase", choices=["r3", "r4", "hardening", "accounts"], default="r3")
    args = parser.parse_args()
    url = (
        json.loads(args.url_file.read_text(encoding="utf-8"))["database_url"]
        if args.url_file
        else os.environ.get("VOYAURA_TEST_POSTGRES_URL", "")
    )
    if not url:
        parser.error("Set VOYAURA_TEST_POSTGRES_URL or provide a local --url-file.")
    parsed = make_url(url)
    if (
        parsed.host not in {"127.0.0.1", "localhost"}
        or parsed.database != "voyaura_r1_test"
    ):
        parser.error(
            "Only the dedicated localhost voyaura_r1_test database is permitted."
        )
    env = {
        **os.environ,
        "VOYAURA_DATABASE_URL": url,
        "VOYAURA_TEST_POSTGRES_URL": url,
        "VOYAURA_AMAP_WEB_KEY": "",
        "VOYAURA_AMAP_WEB_PRIVATE_KEY": "",
        "VOYAURA_AGENT_LLM_ENABLED": "false",
        "VOYAURA_DEEPSEEK_API_KEY": "",
        "VOYAURA_AGENT_LLM_API_KEY": "",
        "VOYAURA_IMAGE_PROVIDER": "disabled",
        "VOYAURA_AUTH_MODE": "owner",
    }
    for command in (
        ["-m", "alembic", "upgrade", "head"],
        [
            "-m",
            "pytest",
            "-q",
            "tests/test_agent.py",
            "tests/test_trip_workflow.py",
            "tests/test_trip_memories.py",
            "tests/test_media_workflow.py",
            *(["tests/test_plan_assurance.py", "tests/test_r4_recovery.py"] if args.phase in {"r4", "hardening", "accounts"} else []),
            *(["tests/test_maintenance.py"] if args.phase in {"hardening", "accounts"} else []),
            *(["tests/test_accounts.py"] if args.phase == "accounts" else []),
            "--junitxml=" + str(ROOT / (".local/" + args.phase + "-postgres.xml")),
        ],
    ):
        subprocess.run(
            [sys.executable, *command], cwd=ROOT / "api", env=env, check=True
        )
    print(
        "Dedicated PostgreSQL migration and real API/database checks passed; provider tests use explicit stubs."
    )


if __name__ == "__main__":
    main()
