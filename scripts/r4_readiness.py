"""Print private readiness via an operator account or explicit legacy owner mode."""

import argparse
import json
from pathlib import Path

from dotenv import dotenv_values
from operator_client import add_account_arguments, operator_client

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".local/api.env")
    add_account_arguments(parser)
    args = parser.parse_args()
    profile = {
        key: value
        for key, value in dotenv_values(args.env_file).items()
        if value is not None
    }
    with operator_client(
        profile, username=args.username, password_file=args.password_file
    ) as client:
        response = client.get("system/readiness")
        response.raise_for_status()
        print(json.dumps(response.json(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
