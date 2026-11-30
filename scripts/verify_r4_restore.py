"""Real SQLite + private MinIO round-trip rehearsal with software test data only.
No personal DB, objects or backup is read. This is not an online production backup tool.
"""
import hashlib
import io
import json
import sqlite3
import uuid
from pathlib import Path

import httpx
from dotenv import dotenv_values
from minio import Minio

ROOT=Path(__file__).resolve().parents[1]


def logical_digest(path):
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        return hashlib.sha256("\n".join(db.iterdump()).encode()).hexdigest()


def main():
    # Only a successful isolated actual-service test can supply the DB snapshot.
    choices=[]
    for folder in (ROOT/".local").glob("r4-live-*"):
        marker=folder/"run.json"
        if marker.exists() and json.loads(marker.read_text()).get("exit_code")==0:
            choices.append(folder)
    if not choices: raise RuntimeError("Run R4 isolated actual-map acceptance first")
    source=max(choices,key=lambda p:p.stat().st_mtime)/"test.db"
    folder=ROOT/".local"/("r4-restore-"+uuid.uuid4().hex[:10]);folder.mkdir()
    backup=folder/"test-backup.db";restored=folder/"restored-test.db"
    with sqlite3.connect(source) as original, sqlite3.connect(backup) as target:
        original.backup(target)
    with sqlite3.connect(backup) as original, sqlite3.connect(restored) as target:
        original.backup(target)
    assert logical_digest(source)==logical_digest(backup)==logical_digest(restored)
    with sqlite3.connect(restored) as db:
        trip_count=db.execute("SELECT COUNT(*) FROM trips").fetchone()[0]
        assert trip_count>=2
        assert db.execute("SELECT COUNT(*) FROM city_visits").fetchone()[0]==0
    profile={k:v for k,v in dotenv_values(ROOT/".local/api.env").items() if v is not None}
    client=Minio(profile["VOYAURA_MINIO_ENDPOINT"],access_key=profile["VOYAURA_MINIO_ACCESS_KEY"],secret_key=profile["VOYAURA_MINIO_SECRET_KEY"],secure=False)
    prefix="voyaura-r4-restore-test-"+uuid.uuid4().hex[:10];buckets=[prefix+"-a",prefix+"-b"]
    raw=(ROOT/"web/public/discover/hangzhou.webp").read_bytes();key="explicit-public-photo-test.webp"
    try:
        for bucket in buckets: client.make_bucket(bucket)
        client.put_object(buckets[0],key,io.BytesIO(raw),len(raw),content_type="image/webp")
        response=client.get_object(buckets[0],key)
        try: saved=response.read()
        finally: response.close();response.release_conn()
        (folder/key).write_bytes(saved)
        client.put_object(buckets[1],key,io.BytesIO(saved),len(saved),content_type="image/webp")
        response=client.get_object(buckets[1],key)
        try: recovered=response.read()
        finally: response.close();response.release_conn()
        assert hashlib.sha256(raw).digest()==hashlib.sha256(recovered).digest()
        endpoint=profile["VOYAURA_MINIO_ENDPOINT"]
        for bucket in buckets: assert httpx.get(f"http://{endpoint}/{bucket}/{key}").status_code==403
        report={"type":"isolated-software-test-backup-restore", "sqlite_integrity":"ok", "logical_digest":logical_digest(restored),
                "trip_count":trip_count,"visited_city_count":0,"object_hash_verified":True,"private_unsigned_status":403,
                "personal_data_read":False,"production_backup_claimed":False,"note":"No concurrent writer; SQLite only. PostgreSQL point-in-time recovery and production full-system recovery are not validated."}
        (folder/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False));print("Restore evidence:",folder)
    finally:
        # Remove only the two freshly created fixture buckets and exact known key.
        for bucket in buckets:
            if client.bucket_exists(bucket):
                client.remove_object(bucket,key);client.remove_bucket(bucket)


if __name__=="__main__": main()
