"""Bounded actual-map/browser acceptance in a new, empty SQLite database. No mocks."""
import json
import os
import secrets
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from dotenv import dotenv_values
from verify_e2e import free_port, wait_ready

ROOT = Path(__file__).resolve().parents[1]


def main():
    profile = {k: v for k, v in dotenv_values(ROOT / ".local/api.env").items() if v is not None}
    if not profile.get("VOYAURA_AMAP_WEB_KEY"):
        raise RuntimeError("Configure an authorized real AMap key first; no real success is claimed.")
    folder = ROOT / ".local" / ("r4-live-" + uuid.uuid4().hex[:10])
    folder.mkdir(parents=True)
    token = secrets.token_urlsafe(32)
    web_port, api_port = free_port(), free_port()
    env = {**os.environ, **profile, "PYTHONUTF8":"1", "PYTHONIOENCODING":"utf-8",
           "VOYAURA_DATABASE_URL":"sqlite:///" + (folder / "test.db").as_posix(),
           "VOYAURA_AUTH_TOKEN":token, "VOYAURA_AUTH_USERNAME":"AuroraRovella",
           "VOYAURA_AGENT_LLM_ENABLED":"false", "VOYAURA_AGENT_LLM_API_KEY":"", "VOYAURA_DEEPSEEK_API_KEY":"",
           "VOYAURA_IMAGE_PROVIDER":"disabled", "VITE_API_BASE_URL":"/api/v1", "VITE_ENABLE_PLANNER_PRACTICE":"false",
           "VOYAURA_DEV_API_URL":f"http://127.0.0.1:{api_port}", "VOYAURA_CORS_ORIGINS":f"http://127.0.0.1:{web_port}",
           "VOYAURA_E2E_TOKEN":token, "VOYAURA_E2E_API_URL":f"http://127.0.0.1:{api_port}/api/v1",
           "VOYAURA_E2E_WEB_URL":f"http://127.0.0.1:{web_port}", "VOYAURA_E2E_R4_REAL":"1",
           "VOYAURA_E2E_R4_FOLDER":str(folder), "VOYAURA_E2E_OUTPUT":str(folder/"artifacts"), "VOYAURA_E2E_REPORT":str(folder / "browser.xml")}
    for command in (["-m","alembic","upgrade","head"],["-m","app.seed"]):
        subprocess.run([sys.executable,*command],cwd=ROOT/"api",env=env,check=True)
    node=shutil.which("node");npm=shutil.which("npm.cmd" if os.name=="nt" else "npm")
    if not node or not npm: raise RuntimeError("Node and npm are required")
    commands=[("api",[sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(api_port)],ROOT/"api"),
              ("web",[node,str(ROOT/"web/node_modules/vite/bin/vite.js"),"preview","--host","127.0.0.1","--port",str(web_port),"--strictPort"],ROOT/"web")]
    processes=[];logs=[];result=1
    try:
        for name,command,cwd in commands:
            log=(folder/f"{name}.log").open("wb");logs.append(log)
            processes.append(subprocess.Popen(command,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)))
        wait_ready(f"http://127.0.0.1:{api_port}/health",processes[0]);wait_ready(f"http://127.0.0.1:{web_port}/",processes[1])
        result=subprocess.call([npm,"run","test:e2e","--","r4-foundation.spec.ts"],cwd=ROOT/"web",env=env)
        return result
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired: process.kill()
        for log in logs: log.close()
        (folder/"run.json").write_text(json.dumps({"type":"real-amap-production-browser","exit_code":result,"personal_database_used":False,"external_model_called":False,"ticket_source":"manual-test-declarations"},indent=2),encoding="utf-8")
        print("R4 isolated real-service evidence:",folder)


if __name__ == "__main__":
    raise SystemExit(main())
