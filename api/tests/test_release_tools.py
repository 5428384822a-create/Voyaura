"""Release and process ownership checks use temporary repos/files, not user data."""

import importlib
import io
import json
import subprocess
import zipfile
from pathlib import Path

import pytest


def test_release_check_rejects_another_consistent_release(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    release = importlib.import_module("release")
    info = tmp_path / "release-info.json"
    info.write_text(json.dumps({"source_commit": "a" * 40}), encoding="utf-8")
    monkeypatch.setattr(release, "INFO", info)
    monkeypatch.setattr(release, "urlopen", lambda *args, **kwargs: io.StringIO(json.dumps({"source_commit": "b" * 40})))
    with pytest.raises(RuntimeError, match="this source candidate"):
        release.check("http://explicit.test", "http://explicit.test")


def test_package_excludes_even_tracked_private_files_and_detects_tampering(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    release = importlib.import_module("release")
    root = tmp_path / "repo"
    (root / "api/app").mkdir(parents=True)
    (root / "web/public").mkdir(parents=True)
    (root / "web/dist").mkdir()
    (root / ".local").mkdir()
    (root / "README.md").write_text("test-only release", encoding="utf-8")
    (root / "api/app/main.py").write_text("# test-only source\n", encoding="utf-8")
    (root / ".env.prod").write_text("AUTH_TOKEN=test-only-secret-not-a-real-key\n", encoding="utf-8")
    (root / ".local/private.db").write_bytes(b"not-a-real-private-database")
    (root / ".gitignore").write_text(
        ".local/\napi/app/release-info.json\nweb/public/version.json\nweb/dist/\nrelease-manifest.json\n",
        encoding="utf-8",
    )
    for args in (["init", "-q"], ["add", "."],
                 ["-c", "user.name=ReleaseTest", "-c", "user.email=test@local.invalid", "commit", "-qm", "fixture"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    monkeypatch.setattr(release, "ROOT", root)
    monkeypatch.setattr(release, "INFO", root / "api/app/release-info.json")
    monkeypatch.setattr(release, "WEB_INFO", root / "web/public/version.json")
    monkeypatch.setattr(release, "MANIFEST", root / "release-manifest.json")
    info = release.prepare("test-only")
    (root / "web/dist/version.json").write_text(json.dumps(info), encoding="utf-8")
    archive = tmp_path / "candidate.zip"
    release.package(archive)
    with zipfile.ZipFile(archive) as bundle:
        assert "README.md" in bundle.namelist()
        assert ".env.prod" not in bundle.namelist()
        assert not any(name.startswith(".local/") for name in bundle.namelist())
        assert not any(b"test-only-secret-not-a-real-key" in bundle.read(name) for name in bundle.namelist())
    assert release.verify()["verified_files"] > 0
    (root / "README.md").write_text("changed after export", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed"):
        release.verify()


def test_stop_does_not_kill_reused_pid(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    runtime = importlib.import_module("r0_runtime")
    file = tmp_path / "state.json"
    file.write_text(json.dumps({"api": {"pid": 12345, "identity": "old"}}), encoding="utf-8")
    monkeypatch.setattr(runtime, "LOCAL", tmp_path)
    monkeypatch.setattr(runtime, "STATE", file)
    monkeypatch.setattr(runtime, "identity", lambda _pid: "new-process")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("A reused PID must never be killed")

    monkeypatch.setattr(runtime.subprocess, "run", forbidden)
    runtime.stop()
    assert json.loads(file.read_text(encoding="utf-8")) == {}
