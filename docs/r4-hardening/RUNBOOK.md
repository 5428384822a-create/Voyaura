# 运行与恢复手册

本机Web5268、API8080、Redis16391、MinIO19300/19301。令牌仅在本目录`.local/access-token.txt`，不放进Git、截图、日志或发行包。原R4的5248等服务保留。

```powershell
# 从干净源码或发行包安装，公共工具/真实模型沿用docs/r4/RUNBOOK.md说明
api/.venv/Scripts/python.exe scripts/r4_runtime.py prepare
api/.venv/Scripts/python.exe scripts/release.py prepare --release r4.1.0-rc.1
npm --prefix web ci
npm --prefix web run build
api/.venv/Scripts/python.exe scripts/r4_runtime.py start
api/.venv/Scripts/python.exe scripts/operations.py status
api/.venv/Scripts/python.exe scripts/monitor.py --samples 1
```

双击`启动_R4加固.cmd`。停止用本目录脚本先排空；强停会提示结果不确定，不能按端口批量杀进程。首次新环境准备公共Redis/MinIO/FFmpeg工具，不复制其他实例的配置或数据。真实SD1.5可保持disabled；缺Provider时如实不可用。服务器的Linux/容器部署需要自行配置ClamAV、私有桶、Worker、Provider和TLS，不能直接套本机Defender路径。

## 维护备份

以下命令由数据负责人在核对备份位置、权限和保留周期后执行；日常研发验收只对隔离测试资料执行过，不擅自备份私人照片。

```powershell
api/.venv/Scripts/python.exe scripts/operations.py --env-file .local/api.env pause --timeout 30
# 只有maintenance_mode=paused后继续；draining列明阻塞任务，先核对/完成或resume处理
api/.venv/Scripts/python.exe scripts/operations.py --env-file .local/api.env backup --output C:/PrivateBackups/new-backup --acknowledge-private-backup
# PostgreSQL追加 --pg-dump C:/path/to/matching/pg_dump.exe
```

保存返回的manifest_sha256到独立可信记录，保留原版本/模型工作流/来源与运行手册。备份应位于受访问控制和加密的磁盘，工具未实现备份加密、云端保留策略或PITR。不把备份当普通源码上传。

## 恢复到全新实例

target.env由维护者新建，包含新数据库URL、独立桶/凭证、endpoint、新Provider文件目录、独立令牌和端口。不可指向原实例。目标PostgreSQL先创建空库；SQLite指定不存在的新文件。服务密钥从秘密管理独立配置，不从备份中推测。

```powershell
api/.venv/Scripts/python.exe scripts/operations.py --env-file .local/api.env restore --backup C:/PrivateBackups/new-backup --manifest-sha256 <独立保存的摘要> --target-env C:/PrivateConfig/new-instance.env --acknowledge-new-resources
# PostgreSQL追加 --pg-restore C:/path/to/matching/pg_restore.exe
api/.venv/Scripts/python.exe scripts/operations.py --env-file C:/PrivateConfig/new-instance.env status
# 核对恢复接口/文件/来源关系、保证新实例配置正确，再启用
api/.venv/Scripts/python.exe scripts/operations.py --env-file C:/PrivateConfig/new-instance.env resume
```

失败恢复目录、数据库和桶保留以便审查，不自动删掉或覆盖重试。新一轮恢复必须选另一组全新目标；restore_binding未verified不能启用。恢复文件是敏感资料，审查后由负责人制定清除策略。

## 验证与发布

```powershell
Push-Location api
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m ruff check app tests
Pop-Location
npm --prefix web run test
npm --prefix web run build
api/.venv/Scripts/python.exe scripts/contracts.py --check
api/.venv/Scripts/python.exe scripts/verify_e2e.py
api/.venv/Scripts/python.exe scripts/verify_hardening_live.py --worker-crash
api/.venv/Scripts/python.exe scripts/verify_hardening_live.py --postgres-config .local/pg-native-restore.json
api/.venv/Scripts/python.exe scripts/verify_postgres.py --url-file .local/pg-hardening.json --phase hardening
api/.venv/Scripts/python.exe scripts/verify_runtime.py --seconds 120
```

PostgreSQL专项要求专用localhost测试库；原生恢复JSON仅指向新建测试库、匹配pg_dump/pg_restore工具。真实故障脚本自建Redis/MinIO子进程，只停止自己的测试进程，模型使用明确配置的localhost服务且只清理本轮UUID。`--worker-crash`等待真实180秒租约，不缩短时间冒充恢复。

服务器发布须另行安排：确认目标提交/产物→备份实际目标数据→维护排空→升级数据库和API/Worker→校验前后端版本与真实Provider→执行少量授权业务→恢复写入。回退应用前核对数据库兼容性；数据库回退使用验证后的备份和对应版本，禁止直接downgrade真实数据。当前没有部署线上。
