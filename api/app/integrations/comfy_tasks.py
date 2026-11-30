"""ComfyUI task protocol with stable IDs and read-only recovery.

ComfyUI does NOT deduplicate /prompt by prompt_id. A recovered task must
therefore query history/queue only, and must never submit /prompt again.
"""

import copy
import hashlib
import json
import time
import uuid
from pathlib import Path

import httpx

from app.config import settings
from app.errors import AppError
from app.image_recovery import local_instance
from app.integrations.image_provider import ComfyUIImageProvider, GeneratedImage


class ReliableComfyProvider(ComfyUIImageProvider):
    def generate_task(
        self,
        source_path,
        *,
        job_id,
        prompt,
        negative_prompt,
        preservation_level,
        on_submission,
        recover_only=False,
        metadata=None,
    ):
        task_id = str(uuid.UUID(str(job_id)))
        metadata = dict(metadata or {})
        submitted = recover_only
        try:
            with httpx.Client(base_url=self.base_url, timeout=30, follow_redirects=False) as client:
                if not recover_only:
                    workflow = copy.deepcopy(self._workflow())
                    self._node(workflow, settings.comfyui_positive_prompt_node_id, "text")[
                        "text"
                    ] = prompt
                    if settings.comfyui_negative_prompt_node_id:
                        self._node(workflow, settings.comfyui_negative_prompt_node_id, "text")[
                            "text"
                        ] = negative_prompt or ""
                    if settings.comfyui_sampler_node_id:
                        sampler = self._node(workflow, settings.comfyui_sampler_node_id, "denoise")
                        sampler["denoise"] = 0.35 if preservation_level == "high" else 0.60
                        sampler["seed"] = int(uuid.UUID(task_id)) % (2**53)
                    output = workflow.get(settings.comfyui_output_node_id, {})
                    if output.get("class_type") != "SaveImage":
                        raise AppError(
                            "COMFYUI_WORKFLOW_INVALID",
                            "工作流必须使用已配置的私有图片输出节点。",
                            status_code=500,
                        )
                    output["inputs"]["filename_prefix"] = f"voyaura/{task_id}"
                    filename = f"voyaura_{task_id}{Path(source_path).suffix}"
                    # This filename is unique to this DB task. It also permits
                    # scoped local cleanup if the process stops after upload.
                    on_submission(
                        task_id, {"provider_files": [f"input/{filename}"], "stage": "uploading", "provider_instance": local_instance()}
                    )
                    with open(source_path, "rb") as source:
                        response = client.post(
                            "/upload/image",
                            files={"image": (filename, source, "application/octet-stream")},
                            data={"overwrite": "true", "type": "input"},
                        )
                    response.raise_for_status()
                    uploaded = response.json()
                    name = str(uploaded.get("name") or "")
                    if name != filename or uploaded.get("subfolder") not in (None, ""):
                        raise AppError(
                            "COMFYUI_UPLOAD_INVALID",
                            "生成服务的输入文件标识不一致。",
                            status_code=502,
                        )
                    self._node(workflow, settings.comfyui_input_node_id, "image")["image"] = name
                    metadata = {
                        "provider_instance": local_instance(),
                        "model_names": self._model_names(workflow),
                        "workflow_sha256": hashlib.sha256(
                            json.dumps(workflow, sort_keys=True).encode()
                        ).hexdigest(),
                        "workflow": workflow,
                        "provider_files": [f"input/{filename}"],
                        "preservation_level": preservation_level,
                    }
                    # Commit the exact workflow and the stable provider ID before
                    # network submission. Any failure after this is reconciled.
                    on_submission(task_id, metadata)
                    submitted = True
                    response = client.post(
                        "/prompt",
                        json={
                            "prompt": workflow,
                            "prompt_id": task_id,
                            "client_id": f"voyaura-{task_id}",
                        },
                    )
                    if response.status_code == 400:
                        raise AppError(
                            "COMFYUI_GENERATION_REJECTED",
                            "生成服务拒绝了工作流，请核对模型和节点配置。",
                            status_code=422,
                        )
                    response.raise_for_status()
                    if response.json().get("prompt_id") != task_id:
                        raise AppError(
                            "IMAGE_RESULT_UNKNOWN",
                            "生成服务未返回一致的任务编号，需要核对结果。",
                            status_code=502,
                        )
                deadline = time.monotonic() + settings.comfyui_timeout_seconds
                while time.monotonic() < deadline:
                    response = client.get(f"/history/{task_id}")
                    response.raise_for_status()
                    entry = response.json().get(task_id)
                    if isinstance(entry, dict):
                        status = entry.get("status") or {}
                        if status.get("status_str") == "error":
                            raise AppError(
                                "COMFYUI_GENERATION_FAILED",
                                "生成服务报告执行失败。",
                                status_code=422,
                            )
                        descriptor = self._output_descriptor(entry)
                        if descriptor is not None:
                            output = client.get("/view", params=descriptor)
                            output.raise_for_status()
                            if len(output.content) > settings.media_photo_max_bytes:
                                raise AppError(
                                    "IMAGE_PROVIDER_OUTPUT_INVALID",
                                    "生成图片超过大小限制。",
                                    status_code=502,
                                )
                            metadata["output"] = descriptor
                            relative = f"output/{descriptor['subfolder']}/{descriptor['filename']}"
                            if (
                                descriptor["type"] == "output"
                                and descriptor["subfolder"] == "voyaura"
                                and descriptor["filename"].startswith(task_id + "_")
                            ):
                                metadata["provider_files"] = list(
                                    dict.fromkeys(metadata.get("provider_files", []) + [relative])
                                )
                            return GeneratedImage(
                                output.content,
                                output.headers.get("content-type", "image/png"),
                                task_id,
                                metadata,
                            )
                        if status.get("completed"):
                            raise AppError(
                                "COMFYUI_OUTPUT_MISSING",
                                "生成任务已结束，但没有图片输出。",
                                status_code=422,
                            )
                    else:
                        response = client.get("/queue")
                        response.raise_for_status()
                        queue = response.json()
                        found = any(
                            isinstance(item, list) and len(item) > 1 and item[1] == task_id
                            for key in ("queue_running", "queue_pending")
                            for item in queue.get(key, [])
                        )
                        if not found:
                            # Also covers ComfyUI restarts and cleared history. Do
                            # not infer "never ran" from absence of evidence.
                            raise AppError(
                                "IMAGE_RESULT_UNKNOWN",
                                "生成服务中找不到可核对的执行结果；不会自动重复生成。",
                                status_code=409,
                            )
                    time.sleep(settings.comfyui_poll_interval_seconds)
                raise AppError(
                    "IMAGE_RESULT_UNKNOWN",
                    "等待结果超时。任务可能仍在执行，请查询执行结果。",
                    status_code=504,
                )
        except AppError:
            raise
        except (httpx.HTTPError, OSError, ValueError, TypeError) as error:
            if submitted:
                raise AppError(
                    "IMAGE_RESULT_UNKNOWN",
                    "生成请求的执行结果暂时无法核对，请稍后查询。",
                    status_code=503,
                ) from error
            raise AppError(
                "COMFYUI_UNAVAILABLE",
                "无法连接本次创作服务，尚未提交生成。",
                status_code=503,
                retryable=True,
            ) from error
