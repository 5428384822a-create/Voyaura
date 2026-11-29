# R2 本机运行与复现

## 独立基线

从`r1.0.0-rc.1`建立`codex/r2-trip-memories`。默认端口5218/8050，不占用R1的5208/8040、R0的5198/8030或原5174。R1/R0数据不复制、不迁移；R2首次启动为空档案。

## 新开发者安装

在R2源码根目录运行，使用Python3.12和Node24 LTS：

```powershell
py -3.12 -m venv api/.venv
api/.venv/Scripts/python.exe -m pip install --require-hashes -r api/requirements-dev.lock
npm --prefix web ci
api/.venv/Scripts/python.exe scripts/release.py prepare --release r2.0.0-rc.1
npm --prefix web run build
api/.venv/Scripts/python.exe scripts/local_setup.py --api-port 8050 --web-port 5218
api/.venv/Scripts/python.exe scripts/r2_runtime.py start
```

release prepare要求干净源码；开发中如需预览可用`--allow-dirty`明确记录开发状态，不能将其打包成干净发行版。Linux使用`api/.venv/bin/python`，venv创建用`python3.12 -m venv api/.venv`。首次安装需要访问包仓库，发行包不夹带本机虚拟环境/node_modules。

如使用已打好的发行包，包内已有前端生产构建和版本文件；安装两端依赖后直接执行local_setup及r2_runtime即可，不需要Git元数据，也不要再次运行release prepare。上面的prepare/build步骤用于Git源码克隆。

初始化只生成本机私有配置、随机访问令牌及空SQLite数据库，执行Alembic到0017并录入城市目录。不会填充旅行记录。令牌位置：`source/.local/access-token.txt`；复制到页面私人档案连接输入框，不发给协作者、不放在URL。

源码根有启动/停止_R2.cmd；桌面R2目录也提供同名入口。日志位于`.local/r2-logs`，仅停止已登记且进程身份匹配的本实例，不按端口批量杀进程。

## 实际体验

1. 在计划页自行输入旅行条件和地点，检查结果并主动保存。在线查询需单独配置/授权；默认本机配置不含地图、模型和影像密钥。
2. 我的→我的行程→查看某次旅行→记录这次旅行。
3. 记一笔实际经历：日期、时间精度、可选计划地点、文字→预览→必要时确认城市到访→保存。
4. 勾选本次旅行的具体素材→授权本次本地读取→整理→编辑正文→应用修改→核对摘要→确认保存。
5. 查看原记录、刷新恢复、继续修改故事、查看历史。旧城市记录在展开区域中经核对后加入，不自动归类。

计划保存不点亮城市；未来日期不可录为已发生；手动记录不冒充GPS证明。无素材时不编造正文。

## 验证命令

在api目录：`.venv/Scripts/python.exe -m ruff check app tests`及`.venv/Scripts/python.exe -m pytest -q`。在web目录：`npm run test`和`npm run build`。

根目录：`api/.venv/Scripts/python.exe scripts/contracts.py --check`及`api/.venv/Scripts/python.exe scripts/verify_e2e.py`。浏览器需要Chrome，或先在web执行`npx playwright install chromium`，设`VOYAURA_E2E_CHANNEL=chromium`。

verify_e2e为每次运行创建隔离数据库与随机令牌、随机端口，不读写个人档案；测试输入明确标注验收用途。它在开发服务器验证真实浏览器+HTTP+DB；发行版本另核对前后端身份和生产构建页面。

PostgreSQL：用本机专用`voyaura_r1_test`测试数据库（沿用既有脚本名称），通过私有JSON的database_url传给`verify_postgres.py --url-file <文件>`；不能传个人库或远端生产库。各用例使用独立schema。

## 上线与回退

本轮未发布服务器。后端/运维需审核生产来源、备份、迁移、鉴权、对象存储、监控及恢复后再发布。0017降级主动拒绝销毁新数据，回退数据库需恢复经核对的备份；保留R1标签不等同可以无备份直接降级生产库。
