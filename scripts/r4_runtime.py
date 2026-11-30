"""R4-owned localhost API/web, media services, workers and optional local model.

No process is stopped unless its PID and creation time match this profile.
Secrets live exclusively in ignored .local files, never command arguments.
"""

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import r0_runtime as runtime

ROOT, LOCAL = runtime.ROOT, runtime.LOCAL
STATE = LOCAL / "r4a-services.json"
STOP_MARKER = LOCAL / "graceful-stop.json"
runtime.STATE = LOCAL / "r4a-processes.json"
runtime.LOGS = LOCAL / "r4a-logs"
runtime.PROFILE_LABEL = "R4账号"


def read_state():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def save_state(records):
    STATE.write_text(json.dumps(records, indent=2), encoding="utf-8")


def initialize():
    if not (LOCAL / "api.env").exists():
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/local_setup.py"),
                "--api-port",
                "8090",
                "--web-port",
                "5288",
            ],
            cwd=ROOT,
            check=True,
            creationflags=runtime.NO_WINDOW,
        )
    profile = runtime.read_profile()
    if "VOYAURA_MEDIA_QUEUE_KEY" not in profile:
        password = secrets.token_hex(24)
        values = {
            "VOYAURA_AUTH_MODE":"accounts",
            "VOYAURA_REGISTRATION_ENABLED":"true",
            "VOYAURA_SESSION_COOKIE_SECURE":"false",
            "VOYAURA_SESSION_COOKIE_NAME":"voyaura_account_5288",
            "VOYAURA_LOCAL_ACCEPTANCE_PORT":"5290",
            "VOYAURA_REDIS_URL": f"redis://:{password}@127.0.0.1:16392/0",
            "VOYAURA_MEDIA_QUEUE_KEY": "voyaura:r4a:media",
            "VOYAURA_IMAGE_QUEUE_KEY": "voyaura:r4a:image",
            "VOYAURA_MINIO_ENDPOINT": "127.0.0.1:19400",
            "VOYAURA_MINIO_ACCESS_KEY": "voyaura_r4_" + secrets.token_hex(6),
            "VOYAURA_MINIO_SECRET_KEY": secrets.token_urlsafe(36),
            "VOYAURA_MINIO_BUCKET": "voyaura-r4a-private",
            "VOYAURA_FFMPEG_PATH": (LOCAL / "tools/ffmpeg/ffmpeg.exe").as_posix(),
            "VOYAURA_FFPROBE_PATH": (LOCAL / "tools/ffmpeg/ffprobe.exe").as_posix(),
            "VOYAURA_COMFYUI_BASE_URL": "http://127.0.0.1:8189",
            "VOYAURA_COMFYUI_WORKFLOW_PATH": (
                ROOT / "infra/workflows/r3-sd15-img2img.json"
            ).as_posix(),
            "VOYAURA_COMFYUI_MANAGED_ROOT": "",
            "VOYAURA_COMFYUI_INPUT_NODE_ID": "2",
            "VOYAURA_COMFYUI_POSITIVE_PROMPT_NODE_ID": "4",
            "VOYAURA_COMFYUI_NEGATIVE_PROMPT_NODE_ID": "5",
            "VOYAURA_COMFYUI_SAMPLER_NODE_ID": "7",
            "VOYAURA_COMFYUI_OUTPUT_NODE_ID": "9",
        }
        with (LOCAL / "api.env").open("a", encoding="utf-8") as file:
            file.write(
                "\n"
                + "\n".join(f"{key}={value}" for key, value in values.items())
                + "\n"
            )
        (LOCAL / "redis-data").mkdir(exist_ok=True)
        (LOCAL / "redis.conf").write_text(
            f"bind 127.0.0.1\nport 16392\nprotected-mode yes\nrequirepass {password}\n"
            'dir "../../redis-data"\nappendonly yes\n',
            encoding="utf-8",
        )
    return runtime.read_profile()


runtime.initialize = initialize


def start_owned(name, command, cwd, env, port=None, health=None):
    records = read_state()
    if runtime.alive(records.get(name)):
        return
    if port:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(
                    f"Port {port} is owned by another service; it was preserved."
                )
    runtime.LOGS.mkdir(parents=True, exist_ok=True)
    with (runtime.LOGS / f"{name}.log").open("ab") as output:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=runtime.NO_WINDOW,
            start_new_session=os.name != "nt",
        )
    records[name] = {"pid": process.pid, "identity": runtime.identity(process.pid)}
    save_state(records)
    deadline = time.monotonic() + (120 if name == "comfyui" else 30)
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{name} stopped; inspect this profile's log.")
        if port is None:
            return
        try:
            if health:
                with urlopen(f"http://127.0.0.1:{port}{health}", timeout=1) as response:
                    if response.status == 200:
                        return
            else:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    return
        except OSError:
            pass
        time.sleep(0.4)
    raise RuntimeError(f"{name} startup timed out; inspect its log before retrying.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "start", "stop", "status"])
    parser.add_argument("--enable-local-model", action="store_true")
    parser.add_argument("--force", action="store_true", help="Force only owned processes to stop; in-flight results may remain unknown")
    args = parser.parse_args()
    if args.action == "status":
        for name, record in {**runtime.state(), **read_state()}.items():
            if isinstance(record, dict):
                print(name, "running" if runtime.alive(record) else "stopped")
        return
    if args.action == "stop":
        owned = {**runtime.state(), **read_state()}
        if not args.force and any(runtime.alive(owned.get(name)) for name in ("api", "media-worker", "image-worker")):
            profile=runtime.read_profile()
            environment={**os.environ,**profile,"PYTHONUTF8":"1"}
            sys.path.insert(0,str(ROOT/"api"))
            os.environ.update(profile)
            from app.database import SessionLocal
            from app.maintenance import mode
            with SessionLocal() as db:prior_mode=mode(db)
            # Queries DB directly; no token or password is put in argv.
            probe=subprocess.run([sys.executable,str(ROOT/"scripts/operations.py"),"pause","--timeout","30"],cwd=ROOT,env=environment,check=False,creationflags=runtime.NO_WINDOW)
            if probe.returncode:
                raise RuntimeError("Still draining tasks; services preserved. Resume maintenance or explicitly choose --force after checking results.")
            if prior_mode == "running":
                from sqlalchemy import text
                with SessionLocal() as db:revision=db.scalar(text("SELECT revision FROM maintenance_control WHERE id=1"))
                STOP_MARKER.write_text(json.dumps({"revision":revision}),encoding="utf-8")
        runtime.stop()
        records = read_state()
        for name in ("image-worker", "media-worker", "comfyui", "minio", "redis"):
            record = records.get(name)
            if runtime.alive(record):
                subprocess.run(
                    ["taskkill", "/PID", str(record["pid"]), "/T", "/F"],
                    capture_output=True,
                    check=False,
                    creationflags=runtime.NO_WINDOW,
                )
            records.pop(name, None)
        save_state(records)
        return
    profile = initialize()
    if args.enable_local_model and not profile.get("VOYAURA_COMFYUI_MANAGED_ROOT"):
        raise RuntimeError("Configure an explicitly managed local ComfyUI path before enabling it.")
    if args.enable_local_model and profile.get("VOYAURA_IMAGE_PROVIDER") != "comfyui":
        path = LOCAL / "api.env"
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                "VOYAURA_IMAGE_PROVIDER=disabled", "VOYAURA_IMAGE_PROVIDER=comfyui"
            ),
            encoding="utf-8",
        )
        profile = runtime.read_profile()
    if args.action == "prepare":
        print("Account profile ready. Initialize the existing owner locally with bootstrap_account.py or register a new traveler in the page.")
        return
    env = {**os.environ, **profile, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if not (ROOT / "web/dist/version.json").exists():
        raise RuntimeError("Prepare a truthful release identity and build the web application first.")
    owned = {**runtime.state(), **read_state()}
    if not any(runtime.alive(owned.get(name)) for name in ("api", "media-worker", "image-worker")):
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT / "api", env=env,
                       check=True, creationflags=runtime.NO_WINDOW)
    if STOP_MARKER.exists():
        sys.path.insert(0,str(ROOT/"api"));os.environ.update(profile)
        from app.database import SessionLocal
        from app.maintenance import resume
        from sqlalchemy import text
        expected=json.loads(STOP_MARKER.read_text(encoding="utf-8"))["revision"]
        with SessionLocal() as db:
            current=db.execute(text("SELECT mode,revision FROM maintenance_control WHERE id=1")).one()
            if current.mode == "paused" and current.revision == expected:resume(db)
        STOP_MARKER.unlink()
    tools = LOCAL / "tools"
    start_owned(
        "redis",
        [str(tools / "redis/redis-server.exe"), "../../redis.conf"],
        tools / "redis",
        env,
        16392,
    )
    minio_env = {
        **env,
        "MINIO_ROOT_USER": profile["VOYAURA_MINIO_ACCESS_KEY"],
        "MINIO_ROOT_PASSWORD": profile["VOYAURA_MINIO_SECRET_KEY"],
        "MINIO_API_CORS_ALLOW_ORIGIN": profile["VOYAURA_CORS_ORIGINS"]
        + ",http://127.0.0.1:5290",
    }
    start_owned(
        "minio",
        [
            str(tools / "minio/minio.exe"),
            "server",
            str(LOCAL / "minio-data"),
            "--address",
            "127.0.0.1:19400",
            "--console-address",
            "127.0.0.1:19401",
        ],
        ROOT,
        minio_env,
        19400,
        "/minio/health/ready",
    )
    if profile.get("VOYAURA_IMAGE_PROVIDER") == "comfyui":
        try:
            with urlopen(profile["VOYAURA_COMFYUI_BASE_URL"] + "/system_stats", timeout=5) as response:
                if response.status != 200:
                    raise OSError("Local model not ready")
            print("Using configured local ComfyUI; its process is not owned/stopped by R4.")
        except OSError:
            print("Configured local model is unavailable; API starts with degraded readiness. Generation may fail.")
    for kind in ("media", "image"):
        start_owned(
            f"{kind}-worker",
            [sys.executable, "-m", f"app.{kind}_worker"],
            ROOT / "api",
            env,
        )
    runtime.start(None)
    print(
        "R4 media services ready. Local model enabled:",
        profile.get("VOYAURA_IMAGE_PROVIDER") == "comfyui",
    )


if __name__ == "__main__":
    main()
