"""Fault injection ONLY in the fresh R4 media acceptance SQLite database.
Creates a deliberately interrupted, never-submitted task; not evidence of a real crash.
"""
import os
import sys
import uuid
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"api"))
from app.models import ImageGenerationJob  # noqa: E402


def main():
    url=os.environ.get("VOYAURA_DATABASE_URL", "")
    if os.environ.get("VOYAURA_E2E_R4_MEDIA")!="1" or not url.startswith("sqlite:///"):
        raise RuntimeError("Only explicitly enabled R4 acceptance permits fault injection")
    path=Path(url.removeprefix("sqlite:///")).resolve()
    if not path.is_relative_to((ROOT/".local").resolve()) or not path.parent.name.startswith("r4-media-"):
        raise RuntimeError("Personal or other databases are forbidden")
    engine=create_engine(url)
    with Session(engine) as db:
        original=db.get(ImageGenerationJob,uuid.UUID(sys.argv[1]))
        if original is None or original.status!="succeeded": raise RuntimeError("An actual acceptance output must exist first")
        job=ImageGenerationJob(id=uuid.uuid4(),client_request_id=uuid.uuid4(),status="unknown",provider="comfyui",
            user_id=original.user_id,city_id=original.city_id,memory_id=original.memory_id,source_asset_id=original.source_asset_id,
            style_id=original.style_id,prompt="[EXPLICIT R4 FAULT INJECTION] Never submitted to the provider",
            source_snapshot=original.source_snapshot,recipe_snapshot=original.recipe_snapshot,
            provider_metadata={"stage":"uploading","provider_files":[],"fault_injection":True},
            failure_code="IMAGE_RESULT_UNKNOWN",failure_message="[软件故障注入] 上传阶段中断，尚未提交生成。")
        job.provider_job_id=str(job.id)
        db.add(job);db.commit();print(job.id)
    engine.dispose()


if __name__=="__main__": main()
