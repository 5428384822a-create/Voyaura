"""Prepare, verify and package a traceable release without local data or secrets."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
INFO = ROOT / "api/app/release-info.json"
WEB_INFO = ROOT / "web/public/version.json"
MANIFEST = ROOT / "release-manifest.json"


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def prepare(release: str, allow_dirty: bool = False) -> dict:
    commit = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain", "--untracked-files=normal"))
    if dirty and not allow_dirty:
        raise RuntimeError("Commit or preserve source changes before preparing a release.")
    info = {
        "product": "Voyaura", "release": release, "source_commit": commit,
        "source_dirty": dirty, "built_at": datetime.now(UTC).isoformat(),
        "channel": "candidate",
    }
    payload = json.dumps(info, ensure_ascii=False, indent=2) + "\n"
    INFO.write_text(payload, encoding="utf-8")
    WEB_INFO.write_text(payload, encoding="utf-8")
    return info


def safe_path(name: str) -> bool:
    path = Path(name)
    forbidden = {".git", ".local", ".venv", "node_modules", "__pycache__", ".pytest_cache"}
    if any(part in forbidden for part in path.parts):
        return False
    if path.name.startswith(".env") and not path.name.endswith(".example"):
        return False
    if path.suffix in {".db", ".sqlite", ".sqlite3", ".log", ".pyc"}:
        return False
    if name.startswith(("api/", "web/", "scripts/", "infra/", "worker/", "docs/r0/", "docs/r1/", "docs/r2/", "docs/r3/", "docs/r4/", "docs/r4-hardening/", "docs/r4-accounts/", "contracts/")):
        return not name.startswith(("infra/data/", "worker/data/", "docs/design/"))
    return name in {
        "README.md", "AGENTS.md", "package.json", ".gitignore", ".dockerignore",
        ".env.example", ".env.prod.example", "docx/THIRD_PARTY_NOTICES.md",
        "docx/RUNBOOK.md", "docx/DEPLOYMENT.md",
        "PLAN.md", "PROGRESS.md", "启动_R0.cmd", "停止_R0.cmd",
        "CONTRIBUTING.md", "启动_R1.cmd", "停止_R1.cmd",
        "启动_R2.cmd", "停止_R2.cmd", "启动_R3.cmd", "停止_R3.cmd", "启动_R4.cmd", "停止_R4.cmd", "启动_R4加固.cmd", "停止_R4加固.cmd", "启动_R4账号.cmd", "停止_R4账号.cmd",
    }


def package(output: Path) -> dict:
    info = json.loads(INFO.read_text(encoding="utf-8"))
    if info.get("source_dirty") or git("status", "--porcelain"):
        raise RuntimeError("Packaging requires a clean, committed source tree.")
    if info.get("source_commit") != git("rev-parse", "HEAD"):
        raise RuntimeError("Build identity is stale. Prepare and rebuild this commit.")
    dist_info = ROOT / "web/dist/version.json"
    if not dist_info.exists() or json.loads(dist_info.read_text(encoding="utf-8")) != info:
        raise RuntimeError("Frontend build identity does not match the API.")
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    names = {name for name in tracked if name and safe_path(name)}
    names.update({"api/app/release-info.json", "web/public/version.json"})
    names.update(path.relative_to(ROOT).as_posix() for path in (ROOT / "web/dist").rglob("*") if path.is_file())
    files = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sorted(names)}
    manifest = {"identity": info, "files": files, "private_data_included": False}
    payload = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    MANIFEST.write_text(payload, encoding="utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise RuntimeError("Output already exists; choose a new release filename.")
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(names):
            archive.write(ROOT / name, name)
        archive.writestr("release-manifest.json", payload)
    return {"archive": str(output), "files": len(files), "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}


def verify() -> dict:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT.resolve()):
            raise RuntimeError("Manifest path escapes release directory.")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise RuntimeError("Release file is missing or changed: " + name)
    return {"verified_files": len(manifest["files"]), "identity": manifest["identity"]}


def check(web_url: str, api_url: str) -> dict:
    with urlopen(web_url.rstrip("/") + "/version.json", timeout=5) as response:
        front = json.load(response)
    with urlopen(api_url.rstrip("/") + "/api/v1/version", timeout=5) as response:
        back = json.load(response)
    if front != back or not back.get("source_commit"):
        raise RuntimeError("Frontend/API release identities differ or are unavailable.")
    if INFO.exists() and json.loads(INFO.read_text(encoding="utf-8")) != back:
        raise RuntimeError("Running build does not match this source candidate.")
    with urlopen(api_url.rstrip("/") + "/health", timeout=5) as response:
        assert response.status == 200
    return {"identity_matches": True, "identity": back, "note": "Build identity and liveness only; not Provider readiness."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    command = sub.add_parser("prepare")
    command.add_argument("--release", default="r1.0.0-rc.1")
    command.add_argument("--allow-dirty", action="store_true")
    command = sub.add_parser("package")
    command.add_argument("--output", type=Path, required=True)
    sub.add_parser("verify")
    command = sub.add_parser("check")
    command.add_argument("--web", default="http://127.0.0.1:5208")
    command.add_argument("--api", default="http://127.0.0.1:8040")
    args = parser.parse_args()
    if args.action == "prepare":
        result = prepare(args.release, args.allow_dirty)
    elif args.action == "package":
        result = package(args.output)
    elif args.action == "verify":
        result = verify()
    else:
        result = check(args.web, args.api)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
