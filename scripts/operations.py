"""Owner-operated maintenance, private backup and new-resource restore.
Configuration and credentials stay in a local env file; never pass credentials in argv.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file",type=Path,default=ROOT/".local/api.env")
    commands=parser.add_subparsers(dest="action",required=True)
    commands.add_parser("status")
    pause=commands.add_parser("pause");pause.add_argument("--timeout",type=int,default=30,choices=range(1,61))
    commands.add_parser("resume")
    backup=commands.add_parser("backup");backup.add_argument("--output",type=Path,required=True);backup.add_argument("--pg-dump",type=Path);backup.add_argument("--acknowledge-private-backup",action="store_true")
    restore=commands.add_parser("restore");restore.add_argument("--backup",type=Path,required=True);restore.add_argument("--manifest-sha256",required=True);restore.add_argument("--target-env",type=Path,required=True);restore.add_argument("--pg-restore",type=Path);restore.add_argument("--acknowledge-new-resources",action="store_true")
    args=parser.parse_args()
    profile={k:v for k,v in dotenv_values(args.env_file).items() if v is not None and k.startswith("VOYAURA_")}
    if not profile.get("VOYAURA_DATABASE_URL"):parser.error("Select a private instance env file with VOYAURA_DATABASE_URL")
    os.environ.update(profile);sys.path.insert(0,str(ROOT/"api"))
    from app.config import settings
    from app.database import SessionLocal
    from app.maintenance import backlog,begin_drain,finish_pause,mode,resume,validate_binding
    from app.errors import AppError
    from app.integrations.media_storage import MediaStorage,get_media_storage
    from app.backup import create_backup,restore_backup
    try:
        if args.action in {"status","pause","resume"}:
            with SessionLocal() as db:
                if args.action=="pause":
                    validate_binding(db);begin_drain(db)
                    deadline=time.monotonic()+args.timeout
                    while True:
                        counts=finish_pause(db)
                        if not any(counts.values()) or time.monotonic()>=deadline:break
                        time.sleep(.25)
                elif args.action=="resume":
                    validate_binding(db);resume(db)
                result={"maintenance_mode":mode(db),"backlog":backlog(db)}
                print(json.dumps(result,ensure_ascii=False,indent=2))
                return 2 if args.action=="pause" and result["maintenance_mode"]!="paused" else 0
        if args.action=="backup":
            result=create_backup(settings.database_url,args.output,get_media_storage(),provider_root=settings.comfyui_managed_root or None,pg_dump=args.pg_dump,acknowledge=args.acknowledge_private_backup)
        else:
            target={k:v for k,v in dotenv_values(args.target_env).items() if v is not None}
            required=["VOYAURA_DATABASE_URL","VOYAURA_MINIO_ENDPOINT","VOYAURA_MINIO_ACCESS_KEY","VOYAURA_MINIO_SECRET_KEY","VOYAURA_MINIO_BUCKET"]
            if not all(target.get(k) for k in required):parser.error("Target env is missing dedicated database/storage settings")
            if target["VOYAURA_DATABASE_URL"]==settings.database_url:parser.error("Restoring over this instance is forbidden")
            if target["VOYAURA_MINIO_ENDPOINT"]==settings.minio_endpoint and target["VOYAURA_MINIO_BUCKET"]==settings.minio_bucket:parser.error("Use a different bucket")
            storage=MediaStorage(endpoint=target["VOYAURA_MINIO_ENDPOINT"],access_key=target["VOYAURA_MINIO_ACCESS_KEY"],secret_key=target["VOYAURA_MINIO_SECRET_KEY"],bucket=target["VOYAURA_MINIO_BUCKET"],secure=target.get("VOYAURA_MINIO_SECURE","false").lower()=="true")
            result=restore_backup(args.backup,args.manifest_sha256,target["VOYAURA_DATABASE_URL"],storage,provider_root=target.get("VOYAURA_COMFYUI_MANAGED_ROOT") or None,protected_provider_root=settings.comfyui_managed_root or None,pg_restore=args.pg_restore,acknowledge=args.acknowledge_new_resources)
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except AppError as error:
        print(json.dumps({"code":error.code,"message":error.message},ensure_ascii=False));return 2
    except (OSError,ValueError,KeyError):
        print(json.dumps({"code":"OPERATION_INCOMPLETE","message":"操作未完成，请核对本机配置与文件；部分产物未标记完整。"},ensure_ascii=False));return 2


if __name__=="__main__":raise SystemExit(main())
