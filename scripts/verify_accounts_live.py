"""Actual two-account media/model/private-URL and native restore acceptance.
Creates only labelled test travel and public-photo derivatives in new DBs/buckets.
"""

import argparse
import hashlib
import io
import json
import os
import secrets
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
from dotenv import dotenv_values
from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from verify_e2e import free_port, wait_ready

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--postgres-config",
        type=Path,
        help="Ignored JSON with fresh source_url, target_url, pg_dump, pg_restore",
    )
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    profile = {
        k: v for k, v in dotenv_values(ROOT / ".local/api.env").items() if v is not None
    }
    if profile.get("VOYAURA_COMFYUI_BASE_URL") != "http://127.0.0.1:8189":
        raise RuntimeError("Explicit localhost model configuration required")
    folder = ROOT / ".local" / ("accounts-live-" + uuid.uuid4().hex[:10])
    folder.mkdir()
    source_url = "sqlite:///" + (folder / "source.db").as_posix()
    target_url = "sqlite:///" + (folder / "restored.db").as_posix()
    pg = (
        json.loads(args.postgres_config.read_text(encoding="utf-8"))
        if args.postgres_config
        else {}
    )
    if pg:
        source_url, target_url = pg["source_url"], pg["target_url"]
    if pg:
        from sqlalchemy import inspect
        from sqlalchemy.engine import make_url

        for url in [source_url, target_url]:
            parsed = make_url(url)
            if parsed.host not in {
                "127.0.0.1",
                "localhost",
            } or not parsed.database.startswith("voyaura_accounts_"):
                raise RuntimeError(
                    "Only new dedicated localhost account-test databases are allowed"
                )
            check_engine = create_engine(url)
            try:
                if inspect(check_engine).get_table_names():
                    raise RuntimeError(
                        "Existing test database preserved; create a new empty account-test database"
                    )
            finally:
                check_engine.dispose()
    redis_port, minio_port, console_port, api_port, target_port = [
        free_port() for _ in range(5)
    ]
    if len({redis_port, minio_port, console_port, api_port, target_port}) != 5:
        raise RuntimeError("Port collision; rerun without changing any other service")
    password = secrets.token_hex(24)
    access = "r4a_test_" + secrets.token_hex(8)
    secret = secrets.token_urlsafe(32)
    token = secrets.token_urlsafe(32)
    bucket = "voyaura-accounts-test-" + uuid.uuid4().hex[:14]
    target_bucket = bucket + "-restored"
    env = {
        **os.environ,
        **profile,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "VOYAURA_DATABASE_URL": source_url,
        "VOYAURA_AUTH_TOKEN": token,
        "VOYAURA_AUTH_USERNAME": "AuroraRovella",
        "VOYAURA_MINIO_ENDPOINT": f"127.0.0.1:{minio_port}",
        "VOYAURA_MINIO_ACCESS_KEY": access,
        "VOYAURA_MINIO_SECRET_KEY": secret,
        "VOYAURA_MINIO_BUCKET": bucket,
        "VOYAURA_REDIS_URL": f"redis://:{password}@127.0.0.1:{redis_port}/0",
        "VOYAURA_MEDIA_QUEUE_KEY": bucket + ":media",
        "VOYAURA_IMAGE_QUEUE_KEY": bucket + ":image",
        "VOYAURA_AMAP_WEB_KEY": "",
        "VOYAURA_AMAP_WEB_PRIVATE_KEY": "",
        "VOYAURA_AGENT_LLM_ENABLED": "false",
        "VOYAURA_AGENT_LLM_API_KEY": "",
        "VOYAURA_DEEPSEEK_API_KEY": "",
        "VOYAURA_IMAGE_PROVIDER": "comfyui",
        "VOYAURA_COMFYUI_TIMEOUT_SECONDS": "150",
    }
    web_port = free_port()
    env.update(
        VOYAURA_AUTH_MODE="accounts",
        VOYAURA_REGISTRATION_ENABLED="true",
        VOYAURA_SESSION_COOKIE_SECURE="false",
        VOYAURA_SESSION_COOKIE_NAME="voyaura_live_" + uuid.uuid4().hex[:8],
        VOYAURA_CORS_ORIGINS=f"http://127.0.0.1:{web_port}",
        VITE_AUTH_MODE="accounts",
        VITE_API_BASE_URL="/api/v1",
        VOYAURA_DEV_API_URL=f"http://127.0.0.1:{api_port}",
        VITE_ENABLE_PLANNER_PRACTICE="false",
    )
    os.environ.update(env)
    sys.path.insert(0, str(ROOT / "api"))
    from app.accounts import initialize_password
    from app.backup import create_backup, restore_backup
    from app.integrations.media_storage import MediaStorage
    from app.maintenance import admitted_write, begin_drain, finish_pause, resume
    from app.models import AccountSession
    from sqlalchemy import func

    tools = ROOT / ".local/tools"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    (folder / "redis-data").mkdir()
    relative = "../../" + folder.name
    (folder / "redis.conf").write_bytes(
        (
            f'bind 127.0.0.1\nport {redis_port}\nprotected-mode yes\nrequirepass {password}\ndir "{relative}/redis-data"\nappendonly yes\n'
        ).encode()
    )
    commands = {
        "redis": (
            [str(tools / "redis/redis-server.exe"), relative + "/redis.conf"],
            tools / "redis",
            env,
        ),
        "minio": (
            [
                str(tools / "minio/minio.exe"),
                "server",
                str(folder / "objects"),
                "--address",
                f"127.0.0.1:{minio_port}",
                "--console-address",
                f"127.0.0.1:{console_port}",
            ],
            ROOT,
            {**env, "MINIO_ROOT_USER": access, "MINIO_ROOT_PASSWORD": secret},
        ),
        "api": (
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
            env,
        ),
        "media-worker": ([sys.executable, "-m", "app.media_worker"], ROOT / "api", env),
        "image-worker": ([sys.executable, "-m", "app.image_worker"], ROOT / "api", env),
    }
    children = {}
    logs = []
    report = {
        "type": "actual-account-media-restore",
        "state": "running",
        "database_kind": "postgresql" if pg else "sqlite",
        "personal_database_used": False,
        "plan_source": "explicit-software-test-places",
        "external_text_model_called": False,
        "checks": [],
    }

    def start(name):
        command, cwd, child_env = commands[name]
        log = (folder / (name + ".log")).open("ab")
        logs.append(log)
        child = subprocess.Popen(
            command,
            cwd=cwd,
            env=child_env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        children[name] = child
        return child

    def stop(name):
        child = children[name]
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)

    def stage(name):
        report["checks"].append(name)
        print("Passed:", name, flush=True)

    clients = {}

    def client(name, target=False):
        value = httpx.Client(
            base_url=f"http://127.0.0.1:{target_port if target else api_port}/api/v1/",
            timeout=45,
            trust_env=False,
        )
        clients[name] = value
        return value

    def api(path, body=None, *, method=None, expected=200, who="a"):
        response = clients[who].request(
            method or ("POST" if body is not None else "GET"),
            path.lstrip("/"),
            json=body,
        )
        if response.status_code != expected:
            raise RuntimeError(
                f"{path}: HTTP {response.status_code}, "
                + response.json().get("error", {}).get("code", "unexpected")
            )
        return response.json()

    def sign(name, username, register=False):
        payload = {"username": username, "password": password}
        if register:
            payload["display_name"] = "[软件验收]" + username
        result = api(
            "auth/register" if register else "auth/login",
            payload,
            expected=201 if register else 200,
            who=name,
        )
        clients[name].headers["X-CSRF-Token"] = result["csrf_token"]
        return result

    def content(url, expected=200, who="a", headers=None, method="GET"):
        if not url.startswith("/api/v1/private-media/"):
            raise RuntimeError("Expected same-origin private media URL")
        base = str(clients[who].base_url).split("/api/v1/")[0]
        response = clients[who].request(method, base + url, headers=headers)
        if response.status_code != expected:
            raise RuntimeError(
                f"Private media HTTP {response.status_code}; expected {expected}"
            )
        return response

    def poll(call, accept, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            result = call()
            if accept(result):
                return result
            time.sleep(0.4)
        raise RuntimeError("Timed out waiting for an actual committed result")

    engine = None
    target_engine = None
    try:
        for command in [["-m", "alembic", "upgrade", "head"], ["-m", "app.seed"]]:
            with (folder / "setup.log").open("ab") as log:
                subprocess.run(
                    [sys.executable, *command],
                    cwd=ROOT / "api",
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=True,
                    creationflags=flags,
                )
        start("redis")
        start("minio")
        wait_ready(
            f"http://127.0.0.1:{minio_port}/minio/health/ready", children["minio"]
        )
        start("api")
        wait_ready(f"http://127.0.0.1:{api_port}/health", children["api"])
        start("media-worker")
        start("image-worker")
        engine = create_engine(source_url)
        with Session(engine) as db, admitted_write(db, "POST"):
            initialize_password(db, "AuroraRovella", password, operator=True)
        for name in ["a", "b", "operator"]:
            client(name)
        sign("a", "ActualTravelerA", True)
        sign("b", "ActualTravelerB", True)
        sign("operator", "AuroraRovella")
        assert api("system/readiness", who="operator")["checks"]["database"] == "ready"
        api("system/operations", who="b", expected=403)
        stage("actual_registration_login_operator_boundary")
        run = api(
            "agent/runs",
            {
                "client_request_id": str(uuid.uuid4()),
                "kind": "plan",
                "goal": "[账号软件验收]测试旅行，不表示真实到访",
                "city_adcode": "440100",
                "city_name": "广州市",
                "start_date": "2025-01-01",
                "days": 1,
                "allow_external": False,
                "allow_model": False,
                "candidates": [
                    {"name": "[软件夹具]地点一", "longitude": 113.3, "latitude": 23.1}
                ],
            },
            expected=201,
        )
        proof = api(
            f"agent/runs/{run['id']}/confirmation",
            {"expected_revision": run["revision"]},
        )
        run = api(
            f"agent/runs/{run['id']}/confirm",
            {k: proof[k] for k in ["confirmation_token", "content_digest"]}
            | {"expected_revision": run["revision"], "acknowledge_unverified": True},
        )
        trip = api("trips/" + run["saved_trip_id"])
        draft = {
            "client_request_id": str(uuid.uuid4()),
            "expected_trip_revision": trip["revision"],
            "title": "[账号验收]公开摄影与合成视频",
            "body": "公共摄影用于软件验证，绝非个人旅行数据。",
            "occurred_on": "2025-01-01",
            "time_precision": "date",
            "mark_city_visited": True,
        }
        proof = api(f"trips/{trip['id']}/records/preview", draft)
        record = api(
            f"trips/{trip['id']}/records/confirm",
            {"draft": draft, "confirmation_token": proof["confirmation_token"]},
        )["record"]
        stage("labelled_trip_record_saved_under_authenticated_user")
        stream = io.BytesIO()
        with Image.open(ROOT / "web/public/discover/hangzhou.webp") as image:
            image = image.convert("RGB")
            image.thumbnail((512, 512))
            exif = Image.Exif()
            exif[0x010E] = "EXPLICIT_ACCOUNT_TEST_METADATA"
            image.save(stream, "JPEG", exif=exif)
        raw = stream.getvalue()
        (folder / "public-photo.jpg").write_bytes(raw)
        with (folder / "ffmpeg.log").open("ab") as log:
            subprocess.run(
                [
                    profile["VOYAURA_FFMPEG_PATH"],
                    "-y",
                    "-loop",
                    "1",
                    "-i",
                    str(folder / "public-photo.jpg"),
                    "-t",
                    "1.2",
                    "-vf",
                    "scale=640:480,format=yuv420p",
                    "-c:v",
                    "libx264",
                    "-an",
                    "-metadata",
                    "comment=EXPLICIT_ACCOUNT_TEST_METADATA",
                    str(folder / "synthetic-test.mp4"),
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
                creationflags=flags,
            )
        media_path = f"cities/440100/memories/{record['id']}/media"

        def upload(data, kind, mime, filename):
            intent = api(
                media_path + "/upload-intents",
                {
                    "client_request_id": str(uuid.uuid4()),
                    "kind": kind,
                    "filename": filename,
                    "mime_type": mime,
                    "byte_size": len(data),
                },
            )
            response = httpx.put(
                intent["upload_url"],
                content=data,
                headers={"Content-Type": mime},
                timeout=30,
            )
            response.raise_for_status()
            api(media_path + "/" + intent["asset_id"] + "/complete", {})
            result = poll(
                lambda: api(f"trips/{trip['id']}/records/{record['id']}/media"),
                lambda value: any(
                    item["id"] == intent["asset_id"] for item in value["media"]
                ),
                90,
            )
            return next(
                item for item in result["media"] if item["id"] == intent["asset_id"]
            )

        photo = upload(raw, "photo", "image/jpeg", "[公开摄影软件验收]source.jpg")
        video = upload(
            (folder / "synthetic-test.mp4").read_bytes(),
            "vlog",
            "video/mp4",
            "[合成视频软件验收]video.mp4",
        )
        assert (
            photo["scan_status"] == "clean"
            and photo["source_sha256"] == hashlib.sha256(raw).hexdigest()
        )
        photo_bytes = content(photo["content_url"]).content
        video_bytes = content(video["content_url"]).content
        assert (
            b"EXPLICIT_ACCOUNT_TEST_METADATA" not in photo_bytes
            and b"EXPLICIT_ACCOUNT_TEST_METADATA" not in video_bytes
        )
        partial = content(video["content_url"], 206, headers={"Range": "bytes=0-63"})
        assert partial.content == video_bytes[:64] and partial.headers[
            "content-range"
        ].startswith("bytes 0-63/")
        content(video["content_url"], method="HEAD")
        content(video["content_url"], 404, who="b", method="HEAD")
        stage("real_minio_defender_photo_video_privacy_and_authenticated_range")
        job = api(
            "image-jobs",
            {
                "client_request_id": str(uuid.uuid4()),
                "source_asset_id": photo["id"],
                "style_id": "watercolor_postcard",
                "caption_mode": "none",
                "allow_source_processing": True,
            },
        )["job"]
        job = poll(
            lambda: api("image-jobs/" + job["id"]),
            lambda value: value["status"] in {"succeeded", "failed", "unknown"},
            210,
        )
        if job["status"] != "succeeded":
            raise RuntimeError(
                "Actual model did not succeed: " + str(job.get("failure_code"))
            )
        generated = content(job["output_url"]).content
        assert hashlib.sha256(generated).hexdigest() == job["output_sha256"]
        content(job["download_url"])
        stage("real_comfyui_output_and_authenticated_download_hash")
        for url in [
            photo["content_url"],
            photo["thumbnail_url"],
            video["content_url"],
            job["output_url"],
            job["download_url"],
        ]:
            content(url, 404, who="b")
        for path in [
            "trips/" + trip["id"],
            "agent/runs/" + run["id"],
            "image-jobs/" + job["id"],
            f"trips/{trip['id']}/records/{record['id']}",
            media_path + "/" + photo["id"] + "/status",
        ]:
            api(path, who="b", expected=404)
        api(
            "image-jobs",
            {
                "client_request_id": str(uuid.uuid4()),
                "source_asset_id": photo["id"],
                "style_id": "watercolor_postcard",
                "allow_source_processing": True,
            },
            who="b",
            expected=404,
        )
        api(
            "image-jobs/" + job["id"] + "/delete-confirm",
            {"client_request_id": str(uuid.uuid4())},
            who="b",
            expected=404,
        )
        api(
            media_path + "/" + photo["id"] + "/delete-confirm",
            {"client_request_id": str(uuid.uuid4())},
            who="b",
            expected=404,
        )
        stage("second_account_cannot_read_generate_delete_or_play_first_accounts_media")
        client("extra")
        sign("extra", "ActualTravelerA")
        content(photo["content_url"], who="extra")
        api("auth/sessions/revoke-others", {})
        content(photo["content_url"], 401, who="extra")
        api("auth/logout", {})
        content(job["output_url"], 401)
        sign("a", "ActualTravelerA")
        stage("logout_and_device_revocation_invalidate_existing_private_urls")
        if not args.no_browser:
            import shutil

            browser_env = {
                **env,
                "VOYAURA_E2E_TOKEN": token,
                "VOYAURA_E2E_OUTPUT": str(folder / "browser-artifacts"),
                "VOYAURA_LIVE_ACCOUNTS": "1",
                "VOYAURA_E2E_WEB_URL": f"http://127.0.0.1:{web_port}",
                "VOYAURA_E2E_API_URL": f"http://127.0.0.1:{api_port}/api/v1",
                "VOYAURA_LIVE_USERNAME": "ActualTravelerA",
                "VOYAURA_LIVE_PASSWORD": password,
                "VOYAURA_LIVE_TRIP_ID": trip["id"],
                "VOYAURA_LIVE_RECORD_ID": record["id"],
                "VOYAURA_LIVE_FOLDER": str(folder),
                "VOYAURA_E2E_REPORT": str(folder / "browser.xml"),
            }
            commands["web"] = (
                [
                    shutil.which("node"),
                    str(ROOT / "web/node_modules/vite/bin/vite.js"),
                    "preview",
                    "--host",
                    "127.0.0.1",
                    "--strictPort",
                    "--port",
                    str(web_port),
                ],
                ROOT / "web",
                browser_env,
            )
            start("web")
            wait_ready(f"http://127.0.0.1:{web_port}/", children["web"])
            with (folder / "browser.log").open("ab") as browser_log:
                subprocess.run(
                    [
                        shutil.which("npm.cmd") or shutil.which("npm"),
                        "run",
                        "test:e2e",
                        "--",
                        "accounts-media.spec.ts",
                    ],
                    cwd=ROOT / "web",
                    env=browser_env,
                    stdout=browser_log,
                    stderr=subprocess.STDOUT,
                    check=True,
                    creationflags=flags,
                )
            stage("production_account_photo_video_work_desktop_mobile_browser")
        with Session(engine) as db:
            begin_drain(db)
        end = time.monotonic() + 50
        while True:
            with Session(engine) as db:
                remaining = finish_pause(db)
            if not any(remaining.values()):
                break
            if time.monotonic() > end:
                raise RuntimeError("Account backup did not drain")
            time.sleep(0.3)
        storage = MediaStorage(
            endpoint=env["VOYAURA_MINIO_ENDPOINT"],
            access_key=access,
            secret_key=secret,
            bucket=bucket,
            secure=False,
        )
        proof = create_backup(
            source_url,
            folder / "backup",
            storage,
            provider_root=profile["VOYAURA_COMFYUI_MANAGED_ROOT"],
            pg_dump=pg.get("pg_dump"),
            acknowledge=True,
        )
        target_storage = MediaStorage(
            endpoint=env["VOYAURA_MINIO_ENDPOINT"],
            access_key=access,
            secret_key=secret,
            bucket=target_bucket,
            secure=False,
        )
        restored_root = folder / "restored-provider"
        restored = restore_backup(
            folder / "backup",
            proof["manifest_sha256"],
            target_url,
            target_storage,
            provider_root=restored_root,
            protected_provider_root=profile["VOYAURA_COMFYUI_MANAGED_ROOT"],
            pg_restore=pg.get("pg_restore"),
            acknowledge=True,
        )
        report["backup"] = proof
        report["restore"] = restored
        target_env = {
            **env,
            "VOYAURA_DATABASE_URL": target_url,
            "VOYAURA_MINIO_BUCKET": target_bucket,
            "VOYAURA_COMFYUI_MANAGED_ROOT": str(restored_root),
            "VOYAURA_IMAGE_PROVIDER": "disabled",
        }
        commands["restored-api"] = (
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(target_port),
            ],
            ROOT / "api",
            target_env,
        )
        start("restored-api")
        wait_ready(f"http://127.0.0.1:{target_port}/health", children["restored-api"])
        client("recovered", True)
        clients["recovered"].cookies.update(clients["a"].cookies)
        api("auth/session", who="recovered", expected=401)
        target_engine = create_engine(target_url)
        with Session(target_engine) as db:
            assert db.scalar(select(func.count(AccountSession.id))) == 0
            resume(db)
        sign("recovered", "ActualTravelerA")
        assert (
            api("trips/" + trip["id"], who="recovered")["requirements_snapshot"]
            == trip["requirements_snapshot"]
        )
        assert content(photo["content_url"], who="recovered").content == photo_bytes
        assert content(video["content_url"], who="recovered").content == video_bytes
        assert content(job["output_url"], who="recovered").content == generated
        stage(
            "native_restore_preserves_accounts_and_media_but_invalidates_all_old_sessions"
        )
        api(
            "image-jobs/" + job["id"] + "/delete-confirm",
            {"client_request_id": str(uuid.uuid4())},
            who="recovered",
        )
        content(job["output_url"], 404, who="recovered")
        assert content(job["output_url"]).content == generated
        assert (
            httpx.get(profile["VOYAURA_COMFYUI_BASE_URL"] + "/history/" + job["id"])
            .json()
            .get(job["id"])
        )
        stage(
            "deleting_restored_account_work_does_not_change_original_files_or_history"
        )
        with Session(engine) as db:
            resume(db)
        api(
            "image-jobs/" + job["id"] + "/delete-confirm",
            {"client_request_id": str(uuid.uuid4())},
        )
        stage("only_this_tests_original_model_artifacts_cleaned_by_owned_deletion")
        report.update(
            state="passed",
            trip_id=trip["id"],
            record_id=record["id"],
            real_model_job_id=job["id"],
            photo_source="Takashishin CC BY 4.0 public-photo derivative",
            video_source="synthetic public-photo test derivative",
        )
        return 0
    except Exception as error:
        report["state"] = "failed"
        report["failure_type"] = type(error).__name__
        raise
    finally:
        for value in clients.values():
            value.close()
        for name in reversed(list(children)):
            stop(name)
        for log in logs:
            log.close()
        if engine:
            engine.dispose()
        if target_engine:
            target_engine.dispose()
        (folder / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("Isolated evidence:", folder, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
