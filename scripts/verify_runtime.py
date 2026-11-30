"""Bounded, read-only runtime probe; reports measured results, not a production SLA."""
import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC,datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file",type=Path,default=ROOT/".local/api.env")
    parser.add_argument("--seconds",type=int,default=120)
    parser.add_argument("--output",type=Path,default=ROOT/".local/runtime-probe.json")
    args=parser.parse_args()
    if not 10<=args.seconds<=600:parser.error("Probe is limited to 10–600 seconds")
    profile=dotenv_values(args.env_file)
    base="http://127.0.0.1:"+profile["VOYAURA_LOCAL_API_PORT"]
    samples=[];failures=[];checks=[]
    with httpx.Client(base_url=base,headers={"Authorization":"Bearer "+profile["VOYAURA_AUTH_TOKEN"]},timeout=15,limits=httpx.Limits(keepalive_expiry=2)) as client:
        def read(path):
            began=time.monotonic()
            try:
                response=client.get(path)
                if response.status_code!=200:return (time.monotonic()-began)*1000,{"path":path,"status":response.status_code}
                return (time.monotonic()-began)*1000,None
            except httpx.HTTPError as error:return (time.monotonic()-began)*1000,{"path":path,"transport_error_type":type(error).__name__}
        start=time.monotonic()
        with ThreadPoolExecutor(max_workers=4) as pool:
            while time.monotonic()-start<args.seconds:
                paths=["/health","/api/v1/auth/me","/api/v1/system/operations","/api/v1/trips?limit=10"]*2
                for elapsed,error in pool.map(read,paths):
                    samples.append(elapsed)
                    if error:failures.append(error)
                checks.append(client.get("/api/v1/system/readiness").json()["status"])
                time.sleep(5)
    ordered=sorted(samples)
    result={"type":"bounded-local-read-probe","checked_at":datetime.now(UTC).isoformat(),"duration_seconds":round(time.monotonic()-start,2),"concurrency":4,"request_count":len(samples),"failures":failures,"latency_ms":{"median":round(statistics.median(samples),2),"p95":round(ordered[min(len(ordered)-1,int(len(ordered)*.95))],2),"max":round(max(samples),2)},"readiness_states":sorted(set(checks)),"writes_performed":False,"production_sla_claimed":False,"passed":not failures and set(checks)=={"ready"}}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result["passed"] else 1


if __name__=="__main__":raise SystemExit(main())
