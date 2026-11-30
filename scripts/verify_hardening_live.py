"""Actual MinIO/Redis/scanner/model backup/restore and dependency-failure acceptance.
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
from sqlalchemy import create_engine,select
from sqlalchemy.orm import Session

from verify_e2e import free_port,wait_ready

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres-config",type=Path,help="Ignored JSON with fresh source_url, target_url, pg_dump, pg_restore")
    parser.add_argument("--worker-crash",action="store_true",help="Terminate only this fixture worker after a real task claim; wait for its actual lease expiry")
    args=parser.parse_args()
    profile={k:v for k,v in dotenv_values(ROOT/".local/api.env").items() if v is not None}
    if profile.get("VOYAURA_COMFYUI_BASE_URL")!="http://127.0.0.1:8189":raise RuntimeError("Explicit localhost model configuration required")
    folder=ROOT/".local"/("hardening-live-"+uuid.uuid4().hex[:10]);folder.mkdir()
    source_url="sqlite:///"+(folder/"source.db").as_posix();target_url="sqlite:///"+(folder/"restored.db").as_posix()
    pg=json.loads(args.postgres_config.read_text(encoding="utf-8")) if args.postgres_config else {}
    if pg:source_url,target_url=pg["source_url"],pg["target_url"]
    redis_port,minio_port,console_port,api_port,target_port=[free_port() for _ in range(5)]
    if len({redis_port,minio_port,console_port,api_port,target_port})!=5:raise RuntimeError("Port collision; rerun without changing any other service")
    password=secrets.token_hex(24);access="r4h_test_"+secrets.token_hex(8);secret=secrets.token_urlsafe(32)
    token=secrets.token_urlsafe(32);target_token=secrets.token_urlsafe(32)
    bucket="voyaura-r4h-test-"+uuid.uuid4().hex[:14];target_bucket=bucket+"-restored"
    env={**os.environ,**profile,"PYTHONUTF8":"1","PYTHONIOENCODING":"utf-8",
         "VOYAURA_DATABASE_URL":source_url,"VOYAURA_AUTH_TOKEN":token,"VOYAURA_AUTH_USERNAME":"AuroraRovella",
         "VOYAURA_MINIO_ENDPOINT":f"127.0.0.1:{minio_port}","VOYAURA_MINIO_ACCESS_KEY":access,"VOYAURA_MINIO_SECRET_KEY":secret,"VOYAURA_MINIO_BUCKET":bucket,
         "VOYAURA_REDIS_URL":f"redis://:{password}@127.0.0.1:{redis_port}/0","VOYAURA_MEDIA_QUEUE_KEY":bucket+":media","VOYAURA_IMAGE_QUEUE_KEY":bucket+":image",
         "VOYAURA_AMAP_WEB_KEY":"","VOYAURA_AMAP_WEB_PRIVATE_KEY":"","VOYAURA_AGENT_LLM_ENABLED":"false","VOYAURA_AGENT_LLM_API_KEY":"","VOYAURA_DEEPSEEK_API_KEY":"",
         "VOYAURA_IMAGE_PROVIDER":"comfyui","VOYAURA_COMFYUI_TIMEOUT_SECONDS":"150"}
    env["VOYAURA_AUTH_MODE"]="owner";env["VITE_AUTH_MODE"]="owner"
    os.environ.update(env);sys.path.insert(0,str(ROOT/"api"))
    from app.backup import create_backup,restore_backup
    from app.integrations.media_storage import MediaStorage
    from app.maintenance import begin_drain,finish_pause,resume
    from app.models import ImageGenerationJob
    tools=ROOT/".local/tools";flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
    (folder/"redis-data").mkdir()
    relative="../../"+folder.name
    (folder/"redis.conf").write_bytes((f"bind 127.0.0.1\nport {redis_port}\nprotected-mode yes\nrequirepass {password}\ndir \"{relative}/redis-data\"\nappendonly yes\n").encode())
    commands={
        "redis":([str(tools/"redis/redis-server.exe"),relative+"/redis.conf"],tools/"redis",env),
        "minio":([str(tools/"minio/minio.exe"),"server",str(folder/"objects"),"--address",f"127.0.0.1:{minio_port}","--console-address",f"127.0.0.1:{console_port}"],ROOT,{**env,"MINIO_ROOT_USER":access,"MINIO_ROOT_PASSWORD":secret}),
        "api":([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(api_port)],ROOT/"api",env),
        "media-worker":([sys.executable,"-m","app.media_worker"],ROOT/"api",env),
        "image-worker":([sys.executable,"-m","app.image_worker"],ROOT/"api",env)}
    children={};logs=[];report={"type":"actual-isolated-hardening","state":"running","database_kind":"postgresql" if pg else "sqlite","personal_database_used":False,"plan_source":"explicit-software-test-places","external_text_model_called":False,"checks":[]}
    def start(name):
        command,cwd,child_env=commands[name];log=(folder/(name+".log")).open("ab");logs.append(log)
        child=subprocess.Popen(command,cwd=cwd,env=child_env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=flags);children[name]=child;return child
    def stop(name):
        child=children[name]
        if child.poll() is None:
            child.terminate();child.wait(timeout=15)
    def stage(name):
        report["checks"].append(name);print("Passed:",name,flush=True)
    def api(path,body=None,*,method=None,expected=200,target=False):
        port=target_port if target else api_port;auth=target_token if target else token
        response=httpx.request(method or ("POST" if body is not None else "GET"),f"http://127.0.0.1:{port}/api/v1"+path,json=body,headers={"Authorization":"Bearer "+auth},timeout=45)
        if response.status_code!=expected:raise RuntimeError(f"{path}: HTTP {response.status_code}, "+response.json().get("error",{}).get("code","unexpected"))
        return response.json()
    def poll(call,accept,timeout=60):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            result=call()
            if accept(result):return result
            time.sleep(.4)
        raise RuntimeError("Timed out waiting for an actual committed result")
    engine=None;target_engine=None
    try:
        for command in [["-m","alembic","upgrade","head"],["-m","app.seed"]]:
            with (folder/"setup.log").open("ab") as log:subprocess.run([sys.executable,*command],cwd=ROOT/"api",env=env,stdout=log,stderr=subprocess.STDOUT,check=True,creationflags=flags)
        start("redis");start("minio");wait_ready(f"http://127.0.0.1:{minio_port}/minio/health/ready",children["minio"])
        start("api");wait_ready(f"http://127.0.0.1:{api_port}/health",children["api"])
        start("media-worker");start("image-worker")
        run=api("/agent/runs",{"client_request_id":str(uuid.uuid4()),"kind":"plan","goal":"[R4加固软件验收] 仅测试备份恢复，不代表实际到访","city_adcode":"440100","city_name":"广州市","start_date":"2025-01-01","days":1,"daily_start":"09:00","daily_end":"18:00","budget_yuan":None,"allow_external":False,"allow_model":False,"candidates":[{"name":"[软件夹具]地点一","longitude":113.3,"latitude":23.1},{"name":"[软件夹具]地点二","longitude":113.301,"latitude":23.101}]},expected=201)
        proof=api(f"/agent/runs/{run['id']}/confirmation",{"expected_revision":run["revision"]})
        run=api(f"/agent/runs/{run['id']}/confirm",{k:proof[k] for k in ["confirmation_token","content_digest"]}|{"expected_revision":run["revision"],"acknowledge_unverified":True})
        trip=api("/trips/"+run["saved_trip_id"])
        draft={"client_request_id":str(uuid.uuid4()),"expected_trip_revision":trip["revision"],"title":"[软件验收] 公共摄影与私有存储","body":"公开西湖摄影，非私人旅行；所有计划地点为显式测试输入。","occurred_on":"2025-01-01","time_precision":"date","mark_city_visited":True}
        proof=api(f"/trips/{trip['id']}/records/preview",draft)
        record=api(f"/trips/{trip['id']}/records/confirm",{"draft":draft,"confirmation_token":proof["confirmation_token"]})["record"]
        stage("formal_trip_and_labelled_test_record_saved_in_isolated_database")
        stream=io.BytesIO()
        with Image.open(ROOT/"web/public/discover/hangzhou.webp") as image:
            image=image.convert("RGB");image.thumbnail((512,512));exif=Image.Exif();exif[0x010E]="EXPLICIT_R4H_TEST";image.save(stream,"JPEG",exif=exif)
        raw=stream.getvalue()
        media_path=f"/cities/440100/memories/{record['id']}/media"
        def upload(filename):
            intent=api(media_path+"/upload-intents",{"client_request_id":str(uuid.uuid4()),"kind":"photo","filename":filename,"mime_type":"image/jpeg","byte_size":len(raw)})
            response=httpx.put(intent["upload_url"],content=raw,headers={"Content-Type":"image/jpeg"},timeout=30);response.raise_for_status()
            api(media_path+"/"+intent["asset_id"]+"/complete",{})
            return intent["asset_id"]
        def media_ready(asset):
            return poll(lambda:api(f"/trips/{trip['id']}/records/{record['id']}/media"),lambda value:any(item["id"]==asset for item in value["media"]),60)
        asset=upload("[软件验收]public-source.jpg");media=media_ready(asset)
        photo=next(item for item in media["media"] if item["id"]==asset)
        assert photo["scan_status"]=="clean" and photo["source_sha256"]==hashlib.sha256(raw).hexdigest()
        stage("actual_private_upload_defender_scan_sanitized_bytes")
        job=api("/image-jobs",{"client_request_id":str(uuid.uuid4()),"source_asset_id":asset,"style_id":"watercolor_postcard","caption_mode":"none","allow_source_processing":True})["job"]
        job=poll(lambda:api("/image-jobs/"+job["id"]),lambda value:value["status"] in ["succeeded","failed","unknown"],180)
        assert job["status"]=="succeeded",job.get("failure_code")
        stage("actual_local_sd15_output")
        stop("redis")
        assert api("/system/readiness")["checks"]["redis"]=="unavailable"
        second=upload("[软件验收]redis-outage.jpg");media_ready(second)
        start("redis");poll(lambda:api("/system/readiness"),lambda value:value["checks"]["redis"]=="ready")
        stage("accepted_media_survived_actual_redis_outage_without_duplicate")
        engine=create_engine(source_url)
        if args.worker_crash:
            from app.models import MediaAsset
            stop("media-worker")
            interrupted=upload("[软件验收]worker-interruption.jpg")
            start("media-worker")
            deadline=time.monotonic()+10
            while True:
                with Session(engine) as db:
                    current=db.get(MediaAsset,uuid.UUID(interrupted))
                    claimed=current.work_token is not None
                    completed=current.upload_status=="ready"
                if claimed:break
                if completed or time.monotonic()>deadline:raise RuntimeError("Could not observe an in-flight claim; no crash success claimed")
                time.sleep(.02)
            stop("media-worker")
            print("Stopped fixture worker after actual claim; waiting for real 180-second lease expiry.",flush=True)
            start("media-worker")
            recovered=poll(lambda:api(f"/trips/{trip['id']}/records/{record['id']}/media"),lambda value:any(item["id"]==interrupted for item in value["media"]),240)
            assert sum(item["id"]==interrupted for item in recovered["media"])==1
            with Session(engine) as db:
                current=db.get(MediaAsset,uuid.UUID(interrupted))
                assert current.work_attempts>=2 and current.work_token is None
            stage("real_worker_process_kill_then_expired_lease_recovers_single_media")
        with Session(engine) as db:begin_drain(db)
        deadline=time.monotonic()+30
        while True:
            with Session(engine) as db:counts=finish_pause(db)
            if not any(counts.values()):break
            if time.monotonic()>deadline:raise RuntimeError("Source could not quiesce")
            time.sleep(.3)
        assert api("/system/readiness")["status"]=="maintenance"
        api("/image-jobs",{},expected=503)
        stage("maintenance_blocks_writes_and_waits_for_committed_tasks")
        storage=MediaStorage(endpoint=env["VOYAURA_MINIO_ENDPOINT"],access_key=access,secret_key=secret,bucket=bucket,secure=False)
        proof=create_backup(source_url,folder/"backup",storage,provider_root=profile["VOYAURA_COMFYUI_MANAGED_ROOT"],pg_dump=pg.get("pg_dump"),acknowledge=True)
        target_storage=MediaStorage(endpoint=env["VOYAURA_MINIO_ENDPOINT"],access_key=access,secret_key=secret,bucket=target_bucket,secure=False)
        restored_root=folder/"restored-provider"
        restored=restore_backup(folder/"backup",proof["manifest_sha256"],target_url,target_storage,provider_root=restored_root,protected_provider_root=profile["VOYAURA_COMFYUI_MANAGED_ROOT"],pg_restore=pg.get("pg_restore"),acknowledge=True)
        report["backup"]=proof;report["restore"]=restored
        stage("native_database_and_all_referenced_objects_provider_files_verified")
        target_env={**env,"VOYAURA_DATABASE_URL":target_url,"VOYAURA_AUTH_TOKEN":target_token,"VOYAURA_MINIO_BUCKET":target_bucket,"VOYAURA_COMFYUI_MANAGED_ROOT":str(restored_root),"VOYAURA_IMAGE_PROVIDER":"disabled"}
        commands["restored-api"]=([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(target_port)],ROOT/"api",target_env)
        start("restored-api");wait_ready(f"http://127.0.0.1:{target_port}/health",children["restored-api"])
        assert api("/trips/"+trip["id"],target=True)["requirements_snapshot"]==trip["requirements_snapshot"]
        assert api("/agent/runs/"+run["id"],target=True)["result"]==run["result"]
        assert api("/image-jobs/"+job["id"],target=True)["output_sha256"]==job["output_sha256"]
        assert httpx.get(api("/image-jobs/"+job["id"],target=True)["download_url"]).status_code==200
        target_engine=create_engine(target_url)
        with Session(target_engine) as db:resume(db)
        api(f"/image-jobs/{job['id']}/delete-confirm",{"client_request_id":str(uuid.uuid4())},target=True)
        assert api("/image-jobs/"+job["id"])["status"]=="succeeded"
        assert httpx.get(profile["VOYAURA_COMFYUI_BASE_URL"]+"/history/"+job["id"]).json().get(job["id"])
        with Session(engine) as db:
            metadata=db.get(ImageGenerationJob,uuid.UUID(job["id"])).provider_metadata
            assert all((Path(profile["VOYAURA_COMFYUI_MANAGED_ROOT"])/name).is_file() for name in metadata["provider_files"])
        stage("restored_http_reads_match_and_clone_delete_keeps_source_files_history")
        with Session(engine) as db:resume(db)
        stop("minio")
        assert api("/system/readiness")["checks"]["storage"]=="unavailable"
        mutation={"client_request_id":str(uuid.uuid4())}
        api(f"/image-jobs/{job['id']}/delete-confirm",mutation,expected=503)
        with Session(engine) as db:assert db.get(ImageGenerationJob,uuid.UUID(job["id"])).deletion_pending
        start("minio");wait_ready(f"http://127.0.0.1:{minio_port}/minio/health/ready",children["minio"])
        result=api(f"/image-jobs/{job['id']}/delete-confirm",mutation)
        assert result["status"]=="deleted"
        assert api(f"/image-jobs/{job['id']}/delete-confirm",mutation)["status"]=="existing"
        assert httpx.get(job["output_url"]).status_code==404
        assert httpx.get(profile["VOYAURA_COMFYUI_BASE_URL"]+"/history/"+job["id"]).json()=={}
        stage("actual_minio_delete_failure_persists_then_idempotent_retry_removes_output")
        report["state"]="passed";report["trip_id"]=trip["id"];report["record_id"]=record["id"];report["real_image_job_id"]=job["id"]
        print("Actual hardening acceptance passed",flush=True);return 0
    except Exception as error:
        report["state"]="failed";report["failure_type"]=type(error).__name__
        raise
    finally:
        for name in reversed(list(children)):
            stop(name)
        for log in logs:log.close()
        if engine:engine.dispose()
        if target_engine:target_engine.dispose()
        (folder/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print("Isolated evidence:",folder,flush=True)


if __name__=="__main__":raise SystemExit(main())
