# R3 运行与复现

## 当前机器

独立目录 `C:\Users\林华斌\Desktop\Voyaura_R3_20261130\source`。Web 5228、API8060、Redis16389、MinIO19100/管理端19101、ComfyUI8189，仅监听localhost。验收浏览器使用5238，请保持空闲。原R2的5218/8050等服务不停止。

双击根目录 `启动_R3.cmd`，或：

```powershell
api/.venv/Scripts/python.exe scripts/r3_runtime.py start --enable-local-model
api/.venv/Scripts/python.exe scripts/r3_runtime.py status
```

启动后访问 http://127.0.0.1:5228/ ，访问令牌在本目录 `.local/access-token.txt`。正式档案初始无旅行、足迹、媒体或作品；软件验收材料只在 `.local/r3-live-*` 的独立数据库/桶。没有上传照片就不会触发模型。只需使用已有城市记录入口即可开始。

停止使用 `停止_R3.cmd` 或 `... r3_runtime.py stop`。仅停止本目录记录且PID/创建时间匹配的进程，保留数据。日志 `.local/r3-logs`；不能按端口批量杀进程。ComfyUI首次加载约30秒，本机后续任务时长随显存/并发变化；不保证固定耗时。

## 新 Windows/NVIDIA 环境

1. 克隆本分支或解压发行包；Python3.12、Node24 LTS、Git、NVIDIA CUDA兼容驱动。
2. `py -3.12 -m venv api/.venv`；`api/.venv/Scripts/python.exe -m pip install --isolated --index-url https://pypi.org/simple --require-hashes -r api/requirements-dev.lock`；`npm --prefix web ci`。
3. 独立准备公共工具：Redis Windows端口的完整DLL/redis-server.exe置 `.local/tools/redis/`；MinIO置 `.local/tools/minio/minio.exe`；FFmpeg/FFprobe置 `.local/tools/ffmpeg/`。参考版本与文件哈希见RESOURCES。只复制公共二进制，不复制旧实例配置/密码/数据。也可使用团队已有独立 Redis/MinIO/FFmpeg服务并修改本机专用配置；runtime便利脚本只管理上述Windows路径。
4. `api/.venv/Scripts/python.exe scripts/install_r3_comfy.py --python C:/path/to/Python312/python.exe`。约2.13GB权重加torch/依赖；脚本固定ComfyUI代码提交与模型SHA256，依赖锁为已实测Windows环境。`--verify-only`核对固定版本及真实CUDA。
5. `api/.venv/Scripts/python.exe scripts/r3_runtime.py prepare` 初始化空数据库/随机私密凭证。核对本机扫描器可用，禁用扫描器不会被视为验收通过。
6. 干净提交/发行包下：`api/.venv/Scripts/python.exe scripts/release.py prepare --release r3.0.0-rc.1`；`npm --prefix web run build`。启动R3。修改过的源码必须如实使用 `--allow-dirty` 并标记本地开发候选，不能冒充已发行版本。

Ubuntu生产可复用现有 PostgreSQL/Redis/MinIO/ClamAV、FFmpeg，按 `.env.example` 与配置类设置各自独立资源；ComfyUI可在Python环境安装固定代码/模型，再设置API-format工作流节点。Windows依赖锁不宣称已在Linux模型环境验收。本轮没有公开部署/服务器验收。

## 验证命令

```powershell
api/.venv/Scripts/python.exe -m ruff check api/app api/tests
# pytest需以api为工作目录
Push-Location api
.venv/Scripts/python.exe -m pytest -q
Pop-Location
npm --prefix web run test
npm --prefix web run build
api/.venv/Scripts/python.exe scripts/contracts.py --check
api/.venv/Scripts/python.exe scripts/verify_e2e.py
api/.venv/Scripts/python.exe scripts/verify_r3_live.py --production
api/.venv/Scripts/python.exe scripts/verify_postgres.py --url-file .local/postgres-test.json
```

普通浏览器回归独立运行并跳过2项需模型的场景；真实R3专用脚本使用实际MinIO/Defender/FFmpeg/ComfyUI，另外执行桌面/手机2项，验证下载字节、视频解码及删除结果。Linux/CI不强行使用FakeScanner替代真实链路；真实模型验收须在已配置机器单独执行。

ComfyUI服务重启后history可能丢失。unknown显示“结果待核对”，先查询；查不到时维护人员核对本任务ID/服务自有文件，不能通过重复提交解决。扫描/存储故障：修复服务后主动重试媒体；删除部分失败：保留原请求编号，使用重试删除。
