from __future__ import annotations

import io
import os
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from typing import Never
from urllib.parse import quote

from minio import Minio
from minio.error import S3Error
from urllib3 import PoolManager, Timeout
from urllib3.exceptions import HTTPError as StorageTransportError

from app.config import settings
from app.errors import AppError


@dataclass(frozen=True)
class StoredObject:
    size: int
    content_type: str


class MediaStorage:
    def __init__(
        self,
        *,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        secure: bool,
    ) -> None:
        self.bucket = bucket
        self.endpoint = endpoint
        self.client = Minio(
            endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
            http_client=PoolManager(timeout=Timeout(connect=3, read=30), retries=0),
        )
        self.health_client = Minio(
            endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
            http_client=PoolManager(timeout=Timeout(connect=2, read=2), retries=0),
        )

    def ensure_bucket(self) -> None:
        try:
            if not self.client.bucket_exists(self.bucket):
                self.client.make_bucket(self.bucket)
        except (S3Error, OSError, StorageTransportError) as exc:
            self._unavailable("ensure_bucket", exc)

    def presigned_put(self, storage_key: str, expires: timedelta) -> str:
        self.ensure_bucket()
        try:
            return self.client.presigned_put_object(self.bucket, storage_key, expires=expires)
        except (S3Error, OSError, StorageTransportError, ValueError) as exc:
            self._unavailable("presign_put", exc)

    def presigned_get(self, storage_key: str, expires: timedelta) -> str:
        if settings.auth_mode == "accounts":
            return "/api/v1/private-media/" + quote(storage_key, safe="/")
        self.ensure_bucket()
        try:
            return self.client.presigned_get_object(self.bucket, storage_key, expires=expires)
        except (S3Error, OSError, StorageTransportError, ValueError) as exc:
            self._unavailable("presign_get", exc)

    def presigned_download(
        self,
        storage_key: str,
        expires: timedelta,
        *,
        filename: str,
    ) -> str:
        if settings.auth_mode == "accounts":
            return "/api/v1/private-media/" + quote(storage_key, safe="/") + "?download=true"
        self.ensure_bucket()
        safe_filename = (
            "".join(
                character
                for character in filename
                if character.isalnum() or character in {"-", "_", "."}
            )
            or "voyaura-image.webp"
        )
        try:
            return self.client.presigned_get_object(
                self.bucket,
                storage_key,
                expires=expires,
                response_headers={
                    "response-content-disposition": f'attachment; filename="{safe_filename}"',
                },
            )
        except (S3Error, OSError, StorageTransportError, ValueError) as exc:
            self._unavailable("presign_download", exc)

    def stat(self, storage_key: str) -> StoredObject:
        try:
            result = self.client.stat_object(self.bucket, storage_key)
            return StoredObject(
                size=int(result.size or 0),
                content_type=str(result.content_type or "application/octet-stream"),
            )
        except S3Error as exc:
            if exc.code in {"NoSuchKey", "NoSuchObject", "NoSuchBucket"}:
                raise AppError(
                    "MEDIA_OBJECT_NOT_FOUND",
                    "尚未在对象存储中找到上传文件，请完成上传后重试。",
                    status_code=409,
                    retryable=True,
                ) from exc
            self._unavailable("stat_object", exc)
        except (OSError, StorageTransportError) as exc:
            self._unavailable("stat_object", exc)

    def read(self, storage_key: str, *, max_bytes: int) -> bytes:
        response = None
        try:
            response = self.client.get_object(self.bucket, storage_key)
            data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise AppError(
                    "MEDIA_FILE_TOO_LARGE",
                    "上传文件超过允许大小。",
                    status_code=413,
                    details={"max_bytes": max_bytes},
                )
            return data
        except AppError:
            raise
        except S3Error as exc:
            if exc.code in {"NoSuchKey", "NoSuchObject", "NoSuchBucket"}:
                raise AppError(
                    "MEDIA_OBJECT_NOT_FOUND",
                    "尚未在对象存储中找到上传文件，请完成上传后重试。",
                    status_code=409,
                    retryable=True,
                ) from exc
            self._unavailable("get_object", exc)
        except (OSError, StorageTransportError) as exc:
            self._unavailable("get_object", exc)
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    def read_prefix(self, storage_key: str, *, length: int = 4096) -> bytes:
        response = None
        try:
            response = self.client.get_object(self.bucket, storage_key, offset=0, length=length)
            return response.read(length)
        except S3Error as exc:
            self._unavailable("get_object_prefix", exc)
        except (OSError, StorageTransportError) as exc:
            self._unavailable("get_object_prefix", exc)
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    def replace(self, storage_key: str, data: bytes, *, content_type: str) -> None:
        try:
            self.client.put_object(
                self.bucket,
                storage_key,
                io.BytesIO(data),
                len(data),
                content_type=content_type,
            )
        except (S3Error, OSError, StorageTransportError) as exc:
            self._unavailable("replace_object", exc)

    def download_to_file(self, storage_key: str, path: str, *, max_bytes: int) -> None:
        stored = self.stat(storage_key)
        if stored.size > max_bytes:
            raise AppError(
                "MEDIA_FILE_TOO_LARGE",
                "上传文件超过允许大小。",
                status_code=413,
                details={"max_bytes": max_bytes},
            )
        response = None
        try:
            response = self.client.get_object(self.bucket, storage_key)
            written = 0
            with open(path, "wb") as destination:
                for chunk in response.stream(1024 * 1024):
                    written += len(chunk)
                    if written > max_bytes:
                        raise AppError(
                            "MEDIA_FILE_TOO_LARGE",
                            "上传文件超过允许大小。",
                            status_code=413,
                            details={"max_bytes": max_bytes},
                        )
                    destination.write(chunk)
        except AppError:
            raise
        except (S3Error, OSError, StorageTransportError) as exc:
            self._unavailable("download_object", exc)
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    def upload_file(self, storage_key: str, path: str, *, content_type: str) -> None:
        try:
            with open(path, "rb") as source:
                self.client.put_object(
                    self.bucket,
                    storage_key,
                    source,
                    os.path.getsize(path),
                    content_type=content_type,
                )
        except (S3Error, OSError, StorageTransportError) as exc:
            self._unavailable("upload_derived_object", exc)

    def remove(self, storage_key: str) -> None:
        try:
            self.client.remove_object(self.bucket, storage_key)
        except (S3Error, OSError, StorageTransportError) as exc:
            self._unavailable("remove_object", exc)

    @staticmethod
    def _unavailable(operation: str, exc: Exception) -> Never:
        raise AppError(
            "MEDIA_STORAGE_UNAVAILABLE",
            "对象存储暂时不可用，请稍后重试。",
            status_code=503,
            details={"operation": operation},
            retryable=True,
        ) from exc


@lru_cache
def get_media_storage() -> MediaStorage:
    return MediaStorage(
        endpoint=settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        bucket=settings.minio_bucket,
        secure=settings.minio_secure,
    )
