# 本机运行、账号迁移与部署配置

## 本机已准备工程

本机工程：`C:\Users\林华斌\Desktop\Voyaura_R4_Accounts_20261130\source`。

Web5288，API8090，Redis16392，MinIO19400/19401；共享已有授权本机 ComfyUI8189，本分支不能停止它。

双击 `启动_R4账号.cmd` 或在源码根运行 `api/.venv/Scripts/python.exe scripts/r4_runtime.py start`。停止用 `停止_R4账号.cmd`，会先排空；只停止本目录记录且PID/创建时间匹配的进程。手动维护暂停不会被普通启动解除，恢复前先核对。

允许注册时，新用户使用页面注册。维护账户 `AuroraRovella` 的本机随机密码在 `.local/operator-password.txt`，不会随源码交付。旧访问令牌不适用于账号版。登录密码不得放在URL、命令行参数、截图或Git中。

## 新开发者复现

使用 Python3.12、Node24，依赖按哈希锁安装。本项目本轮在Windows本机完成真实服务验收；容器/TLS目标环境需另行验收。

```powershell
python -m venv api/.venv
api/.venv/Scripts/python.exe -m pip install --require-hashes -r api/requirements-dev.lock
cd web
npm ci
cd ..
api/.venv/Scripts/python.exe scripts/r4_runtime.py prepare
```

prepare生成本机独立空库和profile。Redis/MinIO/FFmpeg免费工具、Windows Defender和模型路径按 `docs/r4/RUNBOOK.md`、`docs/r3/RUNBOOK.md` 配置到本目录.local。没有配置模型时保持 disabled，不用测试图片冒充生成。不要复制其他实例的数据库、存储桶或凭证。

先显式生成前后端同一身份模式的构建：

```powershell
cd web
$env:VITE_AUTH_MODE='accounts'
npm run build
cd ..
api/.venv/Scripts/python.exe scripts/r4_runtime.py start
```

本轮CMD启动器使用本工程虚拟环境；缺少依赖/工具时应看日志修复，不应停止别的端口服务。

## 旧owner迁移

1. 维护者明确授权备份范围后，用加固版维护/原生备份工具保留旧库、对象、Provider文件及独立校验摘要。
2. 在新目录、新数据库副本验证升级0022；若大小写用户名冲突，先与数据所有者处理。账号注册不能认领已存在的owner名。
3. 切换 API `VOYAURA_AUTH_MODE=accounts`；生产先保持 `VOYAURA_REGISTRATION_ENABLED=false`。前端必须用 `VITE_AUTH_MODE=accounts` 重新构建。
4. 本机隐藏输入初始化旧账号密码，不修改其旅行数据：

```powershell
api/.venv/Scripts/python.exe scripts/bootstrap_account.py --username AuroraRovella --operator
```

也可以使用受保护私有文件 `--password-file .local/operator-password.txt`。已有密码默认拒绝覆盖；维护者受控恢复需明确 `--reset-password`，该操作撤销该账号所有旧会话。没有邮件/短信找回功能，不应虚构可用入口。

5. 旧owner登录后核对记录及媒体；新账号注册后应为空档案，使用复制的他人对象ID/媒体地址应不可访问。停止旧副本或切流属于另行安排的服务器发布任务。

## 本地运维

```powershell
api/.venv/Scripts/python.exe scripts/r4_readiness.py --password-file .local/operator-password.txt
api/.venv/Scripts/python.exe scripts/monitor.py --password-file .local/operator-password.txt
api/.venv/Scripts/python.exe scripts/operations.py status
```

运维登录按实际账号校验operator；密码不输出，临时会话结束后撤销。普通旅客不能读取队列/依赖等运维详情。维护排空、备份和恢复参照加固手册。恢复完成且核对资源绑定后，用 `operations.py resume` 解除paused，再重新登录。

## 生产配置草案（未发布）

复制 `.env.prod.example` 并填写实际凭证；账号模式可以不配置共享 VOYAURA_AUTH_TOKEN。Compose向API注入实际模式，并用同一个 VOYAURA_AUTH_MODE作为Web编译参数，避免前后端错版。

- HTTPS是生产账号的必要条件；生产Cookie强制Secure。经HTTP访问无法保持生产登录，不应关闭Secure来绕过。
- `VOYAURA_PUBLIC_ORIGIN` 必须为实际HTTPS网页origin，API CORS及来源检查按它校验。媒体读取通过同源API代理，不能把私有桶配置为公开读取。
- Docker api只暴露给内部网，现有配置不信任代理头。此时IP限流以实际直连代理IP计数，会更严格；目标服务器应另行设计可信代理地址/真实IP处理，并验证不能通过伪造X-Forwarded-For绕过。不能无条件信任公网客户端发来的代理头。
- 生产注册默认关闭。开放前核对资源容量、备份权限、日志、注册限流和账号恢复值班流程。
- 容器中已有owner可通过交互隐藏输入：`docker compose --env-file .env.prod -f infra/compose.prod.yml run --rm api python scripts/bootstrap_account.py --env-file /dev/null --username AuroraRovella --operator`。
- 部署参数准备完成不表示镜像、ClamAV、HTTPS反向代理或目标服务器已经验收。本轮没有部署或合并main。

## 回退

使用保留的加固目录/标签和该版备份恢复到其独立资源；账号库升级后不允许直接alembic downgrade丢数据。恢复账号版备份会使所有旧登录失效。回退不能自动删除新账号的旅程，先由数据所有者决定迁移范围。
