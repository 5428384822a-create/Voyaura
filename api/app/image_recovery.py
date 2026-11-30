"""Close unresolved tracking only with evidence that execution cannot continue."""
import ctypes
import hashlib
import hmac
import json
import os
import time
from ctypes import wintypes
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.config import settings
from app.errors import AppError


def local_instance():
    """Read a registered local process birth ID; no PID-only assumptions."""
    if not settings.comfyui_process_state_path:
        return None
    try:
        row = json.loads(Path(settings.comfyui_process_state_path).read_text(encoding="utf-8"))["comfyui"]
        pid, expected = int(row["pid"]), str(row["identity"])
        if os.name == "nt":
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel.OpenProcess(0x1000, False, pid)
            if not handle:
                return None
            try:
                values = [wintypes.FILETIME() for _ in range(4)]
                if not kernel.GetProcessTimes(handle, *(ctypes.byref(v) for v in values)):
                    return None
                actual = str((values[0].dwHighDateTime << 32) | values[0].dwLowDateTime)
            finally:
                kernel.CloseHandle(handle)
        else:
            actual = Path(f"/proc/{pid}/stat").read_text().split()[21]
        return hashlib.sha256(f"{pid}:{actual}".encode()).hexdigest() if actual == expected else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def closure_evidence(job):
    if job.status != "unknown" or job.work_token is not None or job.deletion_pending:
        raise AppError("IMAGE_CLOSE_STATE_CONFLICT", "只有已停止本地处理、结果待核对的任务可以结束跟踪。", status_code=409)
    if job.provider != "comfyui" or urlsplit(settings.comfyui_base_url).hostname not in {"127.0.0.1", "localhost"}:
        raise AppError("IMAGE_CLOSE_UNSUPPORTED", "当前服务不支持自动核对结束，需要维护人员处理。", status_code=409)
    try:
        with httpx.Client(base_url=settings.comfyui_base_url, timeout=5) as client:
            response = client.get("/queue"); response.raise_for_status(); queue = response.json()
            if not isinstance(queue, dict) or not all(isinstance(queue.get(key), list) for key in ("queue_running", "queue_pending")):
                raise ValueError("Unrecognized queue response")
            if any(not isinstance(item, list) or len(item) < 2 or not isinstance(item[1], str)
                   for key in ("queue_running", "queue_pending") for item in queue[key]):
                raise ValueError("Unrecognized queue item")
            if any(item[1] == job.provider_job_id
                   for key in ("queue_running", "queue_pending") for item in queue.get(key, [])):
                raise AppError("IMAGE_CLOSE_STILL_ACTIVE", "生成服务仍在执行或排队，请继续查询原任务。", status_code=409)
            response = client.get(f"/history/{job.provider_job_id}"); response.raise_for_status()
            history = response.json()
            if not isinstance(history, dict):
                raise TypeError("Unrecognized history response")
            entry = history.get(job.provider_job_id)
            if entry is not None and (not isinstance(entry, dict)
                                      or not isinstance(entry.get("outputs", {}), dict)
                                      or not isinstance(entry.get("status", {}), dict)):
                raise TypeError("Unrecognized history entry")
    except (httpx.HTTPError, ValueError, TypeError) as error:
        raise AppError("IMAGE_CLOSE_PROVIDER_UNAVAILABLE", "服务不可连接，无法证明任务已停止；暂时保留任务。", status_code=503, retryable=True) from error
    if entry and any(isinstance(value, dict) and value.get("images") for value in (entry.get("outputs") or {}).values()):
        raise AppError("IMAGE_CLOSE_RESULT_AVAILABLE", "已找到生成结果，请先查询并恢复作品。", status_code=409)
    metadata = job.provider_metadata or {}
    instance = local_instance()
    if entry and (entry.get("status") or {}).get("status_str") == "error":
        reason = "provider_reported_error"
    elif metadata.get("stage") == "uploading" and not metadata.get("workflow_sha256"):
        reason = "prompt_not_submitted"
    elif instance and metadata.get("provider_instance") and instance != metadata["provider_instance"]:
        reason = "original_local_process_replaced"
    else:
        raise AppError("IMAGE_CLOSE_UNPROVEN", "尚无充分证据证明执行已结束。不会重复生成或把未知改成成功。", status_code=409)
    return {"reason": reason, "provider_instance": instance, "provider_job_id": job.provider_job_id,
            "notice": "确认后结束本次结果跟踪，允许继续删除相关媒体；不表示从未生成，也不会重新提交生成。"}


def signed_token(job, evidence, expires):
    body = json.dumps([str(job.id), str(job.user_id), job.updated_at.isoformat(), evidence, expires], sort_keys=True)
    return f"{expires}." + hmac.new(settings.auth_token.encode(), body.encode(), hashlib.sha256).hexdigest()


def close_preview(job):
    evidence = closure_evidence(job)
    return {**evidence, "job_id": str(job.id), "confirmation_token": signed_token(job, evidence, int(time.time()) + 120)}


def close_confirm(job, token, acknowledged):
    evidence = closure_evidence(job)
    try:
        expires = int(token.split(".", 1)[0])
    except ValueError:
        expires = 0
    if not acknowledged or expires <= int(time.time()) or not hmac.compare_digest(token, signed_token(job, evidence, expires)):
        raise AppError("IMAGE_CLOSE_CONFIRMATION_INVALID", "结束跟踪的确认已失效，请重新核对。", status_code=409)
    job.provider_metadata = {**(job.provider_metadata or {}), "closure": {**evidence, "closed_by": str(job.user_id), "closed_at": datetime.now(UTC).isoformat(), "prior_failure_code": job.failure_code}}
    job.status = "closed"
    job.failure_code = "IMAGE_TRACKING_CLOSED"
    job.failure_message = "已按核对证据结束跟踪；可继续删除媒体，未重新生成。"
    job.updated_at = datetime.now(UTC)
