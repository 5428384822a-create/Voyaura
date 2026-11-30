# R4 运行、复现与发布边界

## 本机交付

独立目录 `C:\Users\林华斌\Desktop\Voyaura_R4_20261130\source`。Web5248、API8070、Redis16390、MinIO19200/控制台19201。R3的5228/8060与其他实例保留。

双击 `启动_R4.cmd`，或在仓库根运行：

```powershell
api/.venv/Scripts/python.exe scripts/r4_runtime.py start
api/.venv/Scripts/python.exe scripts/r4_runtime.py status
api/.venv/Scripts/python.exe scripts/r4_readiness.py
```

打开 http://127.0.0.1:5248/ 。访问令牌在本目录 `.local/access-token.txt`，只给自己的浏览器使用，不能提交Git或写入公共PPT。个人空档案与 `.local/r4-live-*`、`r4-media-*` 测试数据库和桶分离，页面没有生产演练入口。

本机图像服务经授权复用已有localhost ComfyUI8189，R4不会停止它；其共享不包括R3数据库、对象桶、队列或私人照片。服务未运行时R4启动为降级，实际生成不可用，不伪造结果。工作流用本仓库 `infra/workflows/r3-sd15-img2img.json`，不是新模型。私密配置中的受管目录和PID登记仅用于本轮已知文件清理/进程证据。

`停止_R4.cmd` / `... r4_runtime.py stop` 只停止本目录登记且PID创建时间匹配的API、Web、Worker、Redis、MinIO，保留数据与其他实例。不要按端口批量结束进程。日志 `.local/r4-logs`。

## 新开发环境

1. Python3.12、Node24 LTS、Git。当前本机Node25.8可以构建，但锁文件推荐Node24，CI使用Node24。
2. 安装：

```powershell
py -3.12 -m venv api/.venv
api/.venv/Scripts/python.exe -m pip install --isolated --index-url https://pypi.org/simple --require-hashes -r api/requirements-dev.lock
npm --prefix web ci
api/.venv/Scripts/python.exe scripts/r4_runtime.py prepare
```

3. 独立准备 Redis Windows完整exe/DLL于 `.local/tools/redis`，MinIO于 `.local/tools/minio/minio.exe`，FFmpeg/FFprobe于 `.local/tools/ffmpeg`。只复制公共二进制，不复制旧配置、凭证、数据库或媒体。公共工具的固定版本/来源沿用 [R3资源说明](../r3/RESOURCES.md)。也可由团队配置各自独立服务；便利启动脚本针对Windows本地端口。
4. 在本机 `.local/api.env` 配置已授权高德Web服务密钥与签名密钥。密钥不在Git中；无配置时保留不可用提示。地图底图浏览器Key与后端Web服务Key用途不同。
5. 图像服务可保持 disabled。需要真实创作时，按R3资源和安装脚本准备固定免费ComfyUI/SD1.5模型，独立启动仅监听localhost的服务；配置工作流/节点、受管目录及必要PID创建时间登记。R4不自动启动或接管任意外部模型进程。未配置可信进程登记时不能使用“原进程已替换”作为关闭证据，其他可证结束路径仍可用。
6. 干净源码版本下准备和构建：

```powershell
api/.venv/Scripts/python.exe scripts/release.py prepare --release r4.0.0-rc.1
npm --prefix web run build
api/.venv/Scripts/python.exe scripts/r4_runtime.py start
```

本轮新增0019迁移；启动时在本实例API/Worker均未运行的情况下先升级迁移。更新一个正在运行的实例前，先停止本实例并备份，再启动；不要用未备份的生产库试迁移。源码有修改时必须使用 `--allow-dirty` 并承认为开发候选。

## 可重复验证

```powershell
Push-Location api
.venv/Scripts/python.exe -m ruff check app tests
.venv/Scripts/python.exe -m pytest -q --junitxml=../.local/r4-backend.xml
Pop-Location
npm --prefix web run test
npm --prefix web run build
api/.venv/Scripts/python.exe scripts/contracts.py --check
api/.venv/Scripts/python.exe scripts/verify_e2e.py
# 需要真实地图配置，自动使用新测试DB，不读取个人档案
api/.venv/Scripts/python.exe scripts/verify_r4_live.py
# 需要实际扫描/Redis/MinIO/FFmpeg/ComfyUI，5258保持空闲
api/.venv/Scripts/python.exe scripts/verify_r3_live.py --production --r4
# 仅限专用localhost测试数据库 voyaura_r1_test
api/.venv/Scripts/python.exe scripts/verify_postgres.py --url-file .local/pg-r4-url.json --phase r4
# 只备份/恢复刚完成的隔离验收资料，绝不读取个人库
api/.venv/Scripts/python.exe scripts/verify_r4_restore.py
```

真实模型专用脚本在常规CI中不运行；常规CI的模拟Provider是显式测试替身，不冒充真实联调。桌面与手机均是浏览器视口，不能当作iOS/Android真机验收。

## 数据备份与服务器发布

本次恢复脚本验证无并发写入的SQLite数据和测试私有对象的完整往返，不是生产在线备份工具。生产备份必须由数据负责人确认范围、存储和保留时间：停止本实例写入和Worker；对PostgreSQL使用一致性pg_dump、对SQLite使用backup API；列出私有桶全部引用对象及SHA256，另存必要Provider自有文件/版本；密钥在独立秘密管理中；在全新隔离数据库/桶/Provider目录恢复并验收，不能覆盖已有实例。数据库确认与对象清理恢复仍要对账。

本轮没有执行私人照片备份、生产全库恢复、PITR、目标服务器升级或公开部署。部署前另行安排发布窗口、目标数据库备份和实际Provider联调。R3与R4数据库独立保留；切回R3应用不等于自动降级R4数据库，不对真实数据直接跑alembic downgrade。
