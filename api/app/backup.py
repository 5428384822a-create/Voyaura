"""Offline application snapshots: explicit consent, paused writers, new restore resources.
Backups contain private application data, never configuration secrets. Files are
content-addressed and verified against a separately supplied manifest digest.
"""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import MetaData, create_engine, delete, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.errors import AppError
from app.maintenance import backlog, mode
from app.models import (
    ApiWriteLease,
    ImageGenerationJob,
    MediaAsset,
    RestoreBinding,
    WorkerHeartbeat,
)

EXCLUDED = {
    "worker_heartbeats",
    "api_write_leases",
    "maintenance_control",
    "restore_binding",
    "account_sessions",
    "login_attempts",
}


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while data := stream.read(1024 * 1024):
            digest.update(data)
    return digest.hexdigest()


def reject(code, message):
    raise AppError(code, message, status_code=409)


def business_digest(engine):
    metadata = MetaData()
    metadata.reflect(bind=engine)
    digest = hashlib.sha256()
    with engine.connect() as connection:
        for table in sorted(metadata.tables.values(), key=lambda t: t.name):
            if table.name in EXCLUDED:
                continue
            statement = select(table).order_by(
                *(list(table.primary_key.columns) or list(table.columns))
            )
            digest.update(table.name.encode())
            for row in connection.execute(statement):
                digest.update(
                    json.dumps(
                        list(row),
                        ensure_ascii=False,
                        sort_keys=True,
                        default=str,
                        separators=(",", ":"),
                    ).encode()
                )
    return digest.hexdigest()


def require_paused(engine):
    with Session(engine) as db:
        if mode(db) != "paused" or any(backlog(db).values()):
            reject(
                "BACKUP_NOT_QUIESCENT",
                "请先暂停写入并核对所有在途任务；结果未知的任务不能直接备份为稳定状态。",
            )
        return db.execute(text("SELECT revision FROM maintenance_control WHERE id=1")).scalar_one()


def provider_path(root, relative, job_id):
    from pathlib import PurePosixPath

    parts = PurePosixPath(relative).parts
    job = str(uuid.UUID(str(job_id)))
    valid = (
        len(parts) == 2 and parts[0] == "input" and parts[1].startswith("voyaura_" + job + ".")
    ) or (len(parts) == 3 and parts[:2] == ("output", "voyaura") and parts[2].startswith(job + "_"))
    path = (Path(root) / relative).resolve()
    if not valid or ".." in parts or not path.is_relative_to(Path(root).resolve()):
        reject("BACKUP_PROVIDER_SCOPE_INVALID", "Provider文件不属于当前任务，备份已停止。")
    return path


def pg_command(command, url, *, output=None, restore=None):
    if not command:
        reject("BACKUP_PG_CLIENT_REQUIRED", "需要与PostgreSQL服务器匹配的pg_dump/pg_restore工具。")
    parsed = make_url(url)
    env = {**os.environ, "PGPASSWORD": parsed.password or ""}
    args = [
        str(command),
        "--host",
        parsed.host or "localhost",
        "--port",
        str(parsed.port or 5432),
        "--username",
        parsed.username or "",
    ]
    if restore:
        args += [
            "--exit-on-error",
            "--no-owner",
            "--no-privileges",
            "--dbname",
            parsed.database,
            str(restore),
        ]
    else:
        args += [
            "--format=custom",
            "--no-owner",
            "--no-privileges",
            "--file",
            str(output),
            parsed.database,
        ]
    result = subprocess.run(
        args,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=600,
        check=False,
    )
    if result.returncode:
        reject("BACKUP_PG_COMMAND_FAILED", "数据库备份或恢复工具未成功；未将部分结果标记为完整。")


def create_backup(
    database_url, output, storage, *, provider_root=None, pg_dump=None, acknowledge=False
):
    if not acknowledge:
        reject("BACKUP_CONSENT_REQUIRED", "备份包含私人数据，请先确认备份范围与保存位置。")
    output = Path(output).resolve()
    if output.exists():
        reject("BACKUP_TARGET_EXISTS", "备份目录必须为全新目录，不能覆盖旧备份。")
    engine = create_engine(database_url)
    try:
        revision = require_paused(engine)
        before = business_digest(engine)
        assets = []
        jobs = []
        with Session(engine) as db:
            assets = list(db.scalars(select(MediaAsset)))
            jobs = list(db.scalars(select(ImageGenerationJob)))
            schema = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        objects = {}
        for asset in assets:
            if asset.upload_status == "ready":
                objects[asset.storage_key] = asset.content_sha256
                if asset.thumbnail_key:
                    objects.setdefault(asset.thumbnail_key, None)
        for job in jobs:
            if job.status == "succeeded":
                if not job.output_storage_key:
                    reject("BACKUP_REFERENCE_MISSING", "成功作品缺少文件引用。")
                objects[job.output_storage_key] = job.output_sha256
        expected = sum(storage.stat(key).size for key in objects)
        if shutil.disk_usage(output.parent).free < expected + 64 * 1024 * 1024:
            reject("BACKUP_SPACE_INSUFFICIENT", "备份位置剩余空间不足。")
        output.mkdir()
        (output / "files").mkdir()
        manifest = {
            "format": 1,
            "backup_id": uuid.uuid4().hex,
            "created_at": datetime.now(UTC).isoformat(),
            "kind": engine.dialect.name,
            "schema": schema,
            "business_digest": before,
            "objects": [],
            "provider_files": [],
            "excluded": "Signed-upload staging and expired leases are not durable user media; credentials/configuration are never copied.",
        }
        native = output / (
            "database.sqlite" if engine.dialect.name == "sqlite" else "database.dump"
        )
        if engine.dialect.name == "sqlite":
            with (
                sqlite3.connect(
                    Path(make_url(database_url).database).resolve().as_uri() + "?mode=ro", uri=True
                ) as source,
                sqlite3.connect(native) as target,
            ):
                source.backup(target)
        elif engine.dialect.name == "postgresql":
            pg_command(pg_dump, database_url, output=native)
        else:
            reject("BACKUP_DATABASE_UNSUPPORTED", "当前备份只支持SQLite和PostgreSQL。")
        manifest["database"] = {
            "file": native.name,
            "sha256": file_hash(native),
            "size": native.stat().st_size,
        }
        for key, expected_hash in objects.items():
            temporary = output / "files" / (uuid.uuid4().hex + ".part")
            info = storage.stat(key)
            storage.download_to_file(key, str(temporary), max_bytes=info.size)
            digest = file_hash(temporary)
            if expected_hash and digest != expected_hash:
                reject("BACKUP_OBJECT_HASH_MISMATCH", "媒体内容与记录哈希不一致，备份未完成。")
            saved = output / "files" / digest
            if saved.exists():
                temporary.unlink()
            else:
                temporary.rename(saved)
            manifest["objects"].append(
                {
                    "key": key,
                    "file": "files/" + digest,
                    "sha256": digest,
                    "size": saved.stat().st_size,
                    "mime_type": info.content_type,
                }
            )
        for job in jobs:
            for relative in (job.provider_metadata or {}).get("provider_files", []):
                if not provider_root:
                    reject(
                        "BACKUP_PROVIDER_ROOT_REQUIRED",
                        "缺少受管Provider目录，不能声称文件已完整备份。",
                    )
                original = provider_path(provider_root, relative, job.id)
                if not original.is_file():
                    # Terminal failures may leave an attempted upload filename only.
                    if job.status == "succeeded":
                        reject("BACKUP_PROVIDER_FILE_MISSING", "已完成作品的Provider来源文件缺失。")
                    continue
                digest = file_hash(original)
                saved = output / "files" / digest
                if not saved.exists():
                    shutil.copyfile(original, saved)
                if file_hash(saved) != digest:
                    reject("BACKUP_PROVIDER_HASH_MISMATCH", "Provider文件在复制期间变化。")
                manifest["provider_files"].append(
                    {
                        "job_id": str(job.id),
                        "relative": relative,
                        "file": "files/" + digest,
                        "sha256": digest,
                        "size": saved.stat().st_size,
                    }
                )
        if require_paused(engine) != revision or business_digest(engine) != before:
            reject("BACKUP_SOURCE_CHANGED", "备份期间业务资料或维护状态变化，本次结果不能使用。")
        payload = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        for file in [native, *(output / "files").iterdir()]:
            with file.open("r+b") as stream:
                stream.flush()
                os.fsync(stream.fileno())
        temporary_manifest = output / "manifest.pending"
        with temporary_manifest.open("xb") as stream:
            stream.write(payload.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        temporary_manifest.rename(output / "manifest.json")
        return {
            "backup_id": manifest["backup_id"],
            "manifest_sha256": hashlib.sha256(payload.encode()).hexdigest(),
            "object_count": len(manifest["objects"]),
            "provider_file_count": len(manifest["provider_files"]),
            "business_digest": before,
        }
    finally:
        engine.dispose()


def validated_manifest(folder, expected):
    folder = Path(folder).resolve()
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file() or file_hash(manifest_path) != expected:
        reject("RESTORE_MANIFEST_INVALID", "备份清单与独立保存的摘要不一致。")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != 1:
        reject("RESTORE_FORMAT_UNSUPPORTED", "不支持此备份版本。")
    for entry in [manifest["database"], *manifest["objects"], *manifest["provider_files"]]:
        path = (folder / entry["file"]).resolve()
        if (
            not path.is_relative_to(folder)
            or not path.is_file()
            or path.stat().st_size != entry["size"]
            or file_hash(path) != entry["sha256"]
        ):
            reject("RESTORE_FILE_INVALID", "备份文件缺失、越界或摘要不一致。")
    return manifest


def restore_backup(
    folder,
    expected,
    database_url,
    storage,
    *,
    provider_root=None,
    protected_provider_root=None,
    pg_restore=None,
    acknowledge=False,
):
    if not acknowledge:
        reject("RESTORE_CONSENT_REQUIRED", "请确认恢复到全新数据库、桶与Provider目录。")
    folder = Path(folder).resolve()
    manifest = validated_manifest(folder, expected)
    parsed = make_url(database_url)
    if parsed.get_backend_name() != manifest["kind"]:
        reject("RESTORE_DATABASE_KIND_MISMATCH", "此工具要求源和目标使用相同数据库类型。")
    if storage.client.bucket_exists(storage.bucket):
        reject("RESTORE_BUCKET_EXISTS", "目标桶已存在，拒绝覆盖任何对象。")
    if provider_root:
        provider_root = Path(provider_root).resolve()
        if provider_root.exists():
            reject("RESTORE_PROVIDER_ROOT_EXISTS", "Provider恢复目录必须全新。")
        if protected_provider_root:
            original = Path(protected_provider_root).resolve()
            if provider_root.is_relative_to(original) or original.is_relative_to(provider_root):
                reject("RESTORE_PROVIDER_OVERLAP", "恢复目录不能覆盖或包含原Provider目录。")
    if manifest["provider_files"] and not provider_root:
        reject("RESTORE_PROVIDER_ROOT_REQUIRED", "备份有Provider文件，需要新恢复目录。")
    if parsed.get_backend_name() == "sqlite":
        target = Path(parsed.database).resolve()
        if target.exists() or target.is_relative_to(folder):
            reject("RESTORE_DATABASE_EXISTS", "数据库文件必须是新文件，且不能写入备份目录。")
        target.parent.mkdir(parents=True, exist_ok=True)
    else:
        probe = create_engine(database_url)
        try:
            if inspect(probe).get_table_names():
                reject("RESTORE_DATABASE_EXISTS", "目标数据库必须为空。")
        finally:
            probe.dispose()
    native = folder / manifest["database"]["file"]
    if parsed.get_backend_name() == "sqlite":
        with (
            sqlite3.connect(native.as_uri() + "?mode=ro", uri=True) as source,
            sqlite3.connect(target) as dest,
        ):
            source.backup(dest)
    else:
        pg_command(pg_restore, database_url, restore=native)
    engine = create_engine(database_url)
    try:
        with Session(engine) as db:
            db.merge(RestoreBinding(id=1,bucket=storage.bucket,endpoint=storage.endpoint,
                provider_root=str(provider_root) if provider_root else None,backup_id=manifest["backup_id"],status="restoring"))
            db.commit()
        if engine.dialect.name == "sqlite":
            with engine.connect() as connection:
                if (
                    connection.exec_driver_sql("PRAGMA integrity_check").scalar() != "ok"
                    or connection.exec_driver_sql("PRAGMA foreign_key_check").first()
                ):
                    reject("RESTORE_DATABASE_INTEGRITY_FAILED", "恢复数据库完整性检查未通过。")
        if business_digest(engine) != manifest["business_digest"]:
            reject("RESTORE_DATABASE_DIGEST_MISMATCH", "恢复数据库业务摘要不一致，未启动恢复实例。")
        storage.ensure_bucket()
        for entry in manifest["objects"]:
            storage.upload_file(
                entry["key"], str(folder / entry["file"]), content_type=entry["mime_type"]
            )
            with TemporaryDirectory(prefix="voyaura-restore-check-") as scratch:
                check = Path(scratch) / "object"
                storage.download_to_file(entry["key"], str(check), max_bytes=entry["size"])
                if file_hash(check) != entry["sha256"]:
                    reject("RESTORE_OBJECT_HASH_MISMATCH", "恢复后文件哈希不一致。")
        if provider_root:
            provider_root.mkdir(parents=True)
            for entry in manifest["provider_files"]:
                path = provider_path(provider_root, entry["relative"], entry["job_id"])
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(folder / entry["file"], path)
                if file_hash(path) != entry["sha256"]:
                    reject("RESTORE_PROVIDER_HASH_MISMATCH", "Provider恢复文件不一致。")
        with Session(engine) as db:
            db.execute(delete(ApiWriteLease))
            for row in db.scalars(select(WorkerHeartbeat)):
                row.status = "stopped"
            for job in db.scalars(select(ImageGenerationJob)):
                job.provider_metadata = {
                    **(job.provider_metadata or {}),
                    "restore_provenance": {
                        "backup_id": manifest["backup_id"],
                        "source_history_detached": True,
                    },
                }
            db.merge(
                RestoreBinding(
                    id=1,
                    bucket=storage.bucket,
                    endpoint=storage.endpoint,
                    provider_root=str(provider_root) if provider_root else None,
                    backup_id=manifest["backup_id"],
                    status="verified",
                )
            )
            # Backup includes data, not live session authority. Future account tables
            # are invalidated by name even when restoring from an account release.
            if inspect(engine).has_table("account_sessions"):
                db.execute(text("DELETE FROM account_sessions"))
            db.commit()
            if mode(db) != "paused":
                reject("RESTORE_NOT_PAUSED", "恢复实例必须保持维护暂停状态。")
        return {
            "backup_id": manifest["backup_id"],
            "database_verified": True,
            "objects_verified": len(manifest["objects"]),
            "provider_files_verified": len(manifest["provider_files"]),
            "kept_paused": True,
            "source_history_detached": True,
        }
    finally:
        engine.dispose()
