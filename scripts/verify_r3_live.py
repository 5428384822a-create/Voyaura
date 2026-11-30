"""Actual private media + local ComfyUI browser acceptance in a fresh test DB/bucket.

Reads only this checkout's private service configuration. No personal media or
production database is read. Test content is explicitly labelled software input.
"""

import argparse
import io
import json
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
from dotenv import dotenv_values
from PIL import Image
from verify_e2e import free_port, wait_ready

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--r4", action="store_true", help="Run R3 regression with R4 isolated media services")
    args = parser.parse_args()
    profile = {
        k: v for k, v in dotenv_values(ROOT / ".local/api.env").items() if v is not None
    }
    if profile.get("VOYAURA_COMFYUI_BASE_URL") != "http://127.0.0.1:8189":
        raise RuntimeError(
            "This acceptance requires the explicitly configured R3 localhost model."
        )
    folder = ROOT / ".local" / (("r4-media-" if args.r4 else "r3-live-") + uuid.uuid4().hex[:10])
    folder.mkdir(parents=True)
    # This fixed local origin is included in R3 MinIO's explicit CORS allowlist.
    web_port, api_port = (int(profile.get("VOYAURA_LOCAL_ACCEPTANCE_PORT", "5258")) if args.r4 else 5238), free_port()
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", web_port)) == 0:
            raise RuntimeError(
                f"Acceptance port {web_port} is in use; its owner was preserved."
            )
    token = secrets.token_urlsafe(32)
    bucket = ("voyaura-r4-test-" if args.r4 else "voyaura-r3-test-") + uuid.uuid4().hex[:16]
    env = {
        **os.environ,
        **profile,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "VOYAURA_DATABASE_URL": "sqlite:///" + (folder / "test.db").as_posix(),
        "VOYAURA_AUTH_TOKEN": token,
        "VOYAURA_AUTH_USERNAME": "AuroraRovella",
        "VOYAURA_MINIO_BUCKET": bucket,
        "VOYAURA_MEDIA_QUEUE_KEY": bucket + ":media",
        "VOYAURA_IMAGE_QUEUE_KEY": bucket + ":image",
        "VOYAURA_IMAGE_PROVIDER": "comfyui",
        "VOYAURA_COMFYUI_TIMEOUT_SECONDS": "120",
        "VOYAURA_AGENT_LLM_ENABLED": "false",
        "VOYAURA_AGENT_LLM_API_KEY": "",
        "VOYAURA_DEEPSEEK_API_KEY": "",
        "VOYAURA_AMAP_WEB_KEY": "",
        "VOYAURA_AMAP_WEB_PRIVATE_KEY": "",
        "VOYAURA_CORS_ORIGINS": f"http://127.0.0.1:{web_port}",
        "VOYAURA_DEV_API_URL": f"http://127.0.0.1:{api_port}",
        "VITE_API_BASE_URL": "/api/v1",
        "VITE_ENABLE_PLANNER_PRACTICE": "false",
        "VOYAURA_E2E_TOKEN": token,
        "VOYAURA_E2E_API_URL": f"http://127.0.0.1:{api_port}/api/v1",
        "VOYAURA_E2E_WEB_URL": f"http://127.0.0.1:{web_port}",
        "VOYAURA_E2E_R3_REAL": "1",
        "VOYAURA_E2E_R3_FOLDER": str(folder),
        "VOYAURA_E2E_R4_MEDIA": "1" if args.r4 else "0",
        "VOYAURA_E2E_PYTHON": sys.executable,
        "VOYAURA_E2E_OUTPUT": str(folder / "artifacts"),
        "VOYAURA_E2E_REPORT": str(folder / "browser.xml"),
    }
    env["VOYAURA_AUTH_MODE"]="owner";env["VITE_AUTH_MODE"]="owner"
    # Public, credited photography; EXIF marker and the video below are explicitly
    # synthetic test derivatives, never claims of personal travel or original capture.
    source = ROOT / "web/public/discover/hangzhou.webp"
    exif = Image.Exif()
    exif[0x010E] = "R3_TEST_PRIVATE_METADATA"
    with Image.open(source) as image:
        image = image.convert("RGB")
        image.thumbnail((768, 768))
        stream = io.BytesIO()
        image.save(stream, format="JPEG", exif=exif)
        (folder / "public-photo-test.jpg").write_bytes(stream.getvalue())
    with (folder / "ffmpeg-setup.log").open("wb") as log:
        subprocess.run(
            [
                profile["VOYAURA_FFMPEG_PATH"],
                "-y",
                "-loop",
                "1",
                "-i",
                str(folder / "public-photo-test.jpg"),
                "-t",
                "1.2",
                "-vf",
                "scale=640:480,format=yuv420p",
                "-c:v",
                "libx264",
                "-an",
                "-metadata",
                "comment=R3_TEST_PRIVATE_METADATA",
                str(folder / "synthetic-video-test.mp4"),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    for command in (["-m", "alembic", "upgrade", "head"], ["-m", "app.seed"]):
        subprocess.run(
            [sys.executable, *command], cwd=ROOT / "api", env=env, check=True
        )
    node = shutil.which("node")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not node or not npm:
        raise RuntimeError("Node/npm are required.")
    web = [node, str(ROOT / "web/node_modules/vite/bin/vite.js")]
    if args.production:
        if not (ROOT / "web/dist/index.html").is_file():
            raise RuntimeError("Build the candidate before production acceptance.")
        web.append("preview")
    web += ["--host", "127.0.0.1", "--port", str(web_port), "--strictPort"]
    processes, logs = [], []
    try:
        commands = [
            (
                "api",
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(api_port),
                ],
                ROOT / "api",
            ),
            ("web", web, ROOT / "web"),
            ("media-worker", [sys.executable, "-m", "app.media_worker"], ROOT / "api"),
            ("image-worker", [sys.executable, "-m", "app.image_worker"], ROOT / "api"),
        ]
        for name, command, cwd in commands:
            log = (folder / f"{name}.log").open("wb")
            logs.append(log)
            processes.append(
                subprocess.Popen(
                    command,
                    cwd=cwd,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            )
        wait_ready(f"http://127.0.0.1:{api_port}/health", processes[0])
        wait_ready(f"http://127.0.0.1:{web_port}/", processes[1])
        result = subprocess.call(
            [npm, "run", "test:e2e", "--", "r3-media.real.spec.ts"],
            cwd=ROOT / "web",
            env=env,
        )
        if result == 0:
            for kind in ("desktop", "mobile"):
                shots = folder / kind
                with Image.open(shots / "private-photo.jpg") as clean:
                    assert len(clean.getexif()) == 0, "Private photo retained EXIF"
                with Image.open(shots / "generated.webp") as generated:
                    assert generated.width <= 512 and generated.height <= 512
                    assert len(generated.getexif()) == 0
                video = subprocess.check_output(
                    [
                        profile["VOYAURA_FFPROBE_PATH"],
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration:format_tags:stream=codec_name,width,height",
                        "-of",
                        "json",
                        str(shots / "private-video.mp4"),
                    ],
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                assert "R3_TEST_PRIVATE_METADATA" not in video
                metadata = json.loads(video)
                assert any(
                    stream.get("codec_name") == "h264" for stream in metadata["streams"]
                )
                with (shots / "file-verification.json").open(
                    "w", encoding="utf-8"
                ) as file:
                    json.dump(
                        {
                            "photo_exif_removed": True,
                            "generated_size_max": 512,
                            "video_h264": True,
                            "video_test_metadata_removed": True,
                        },
                        file,
                        indent=2,
                    )
            with sqlite3.connect(folder / "test.db") as database:
                cleanups = database.execute(
                    "SELECT status, payload FROM object_cleanups WHERE kind='asset'"
                ).fetchall()
                assert len(cleanups) == 2
                for status, payload_json in cleanups:
                    assert status == "succeeded"
                    payload = json.loads(payload_json)
                    for relative in payload.get("provider_files", []):
                        assert not (
                            Path(profile["VOYAURA_COMFYUI_MANAGED_ROOT"]) / relative
                        ).exists()
                    for provider_id in payload.get("provider_jobs", []):
                        assert (
                            httpx.get(
                                profile["VOYAURA_COMFYUI_BASE_URL"]
                                + f"/history/{provider_id}"
                            ).json()
                            == {}
                        )
            print(
                "Actual byte checks passed: EXIF removal, H264 playback/metadata, scoped provider files/history cleanup."
            )
        manifest = {
            "type": "actual-local-services",
            "browser_exit_code": result,
            "production_build": args.production,
            "bucket": bucket,
            "personal_database_used": False,
            "public_photo": "web/public/discover/hangzhou.webp",
            "photographer": "Takashishin",
            "license": "CC BY 4.0",
            "note": "Public source and explicitly synthetic video/metadata; no actual personal trip is claimed.",
        }
        (folder / "run.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return result
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True,
                        check=False,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                else:
                    process.terminate()
        for log in logs:
            log.close()
        print("R3 isolated actual-service evidence:", folder)


if __name__ == "__main__":
    raise SystemExit(main())
