# Voyaura · R1 协作开发版

旅行需求→核对条件→真实地点与交通→编辑安排→明确确认→正式行程→恢复与继续修订。

- 协作分支：[codex/r1-trip-workflow](https://github.com/5428384822a-create/Voyaura/tree/codex/r1-trip-workflow)。团队入口：[docs/r1/README.md](docs/r1/README.md)。
- 稳定基线：[r0.1.0-rc.2](https://github.com/5428384822a-create/Voyaura/tree/r0.1.0-rc.2)，3d81dec；保留原R0标签和发行包。
- R1为本地候选；未部署服务器，未合并main。当前已验证与待验收见[交接状态](docs/r1/HANDOFF.md)。

## 运行

推荐Python3.12、Node24 LTS。当前Windows本机使用Python3.12.8/Node25.8.1；GitHub Node24构建已通过，部分本机开发依赖有engine提示。首次安装（使用uv；已将python指向3.12时也可直接运行安装脚本）：

```powershell
uv run --no-project --python 3.12 python scripts/install.py --dependencies-only
api/.venv/Scripts/python.exe scripts/release.py prepare --release r1.0.0-rc.1
npm --prefix web run build
api/.venv/Scripts/python.exe scripts/r1_runtime.py start
```

已安装的本机目录可双击启动_R1.cmd。网页http://127.0.0.1:5208/，API http://127.0.0.1:8040/docs。首次启动创建独立.local档案、随机令牌，迁移并初始化空数据库；不复制私人照片、原令牌和原库。连接档案时本机读取.local/access-token.txt，不把令牌放进URL或共享仓库。

源码ZIP没有.git时直接使用包内构建与元数据，先运行`python scripts/release.py verify`，再安装依赖和start，无需prepare。不要把整个含.local的开发目录分享出去。

需要地图时用`start --map-config-file 本机配置文件路径`，仅取VOYAURA_AMAP_WEB_KEY和VOYAURA_AMAP_WEB_PRIVATE_KEY，启动工具只记住路径。配置不等于本次授权；生成和交通刷新各自明确授权。默认模型/影像关闭。没有JS地图Key时显示真实坐标示意，非导航底图。

停止：`api/.venv/Scripts/python.exe scripts/r1_runtime.py stop`。仅停止本R1登记且创建时间匹配的进程，不清数据，不停止R0或原项目。

## 验证

```powershell
# api目录
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m ruff check app tests
# web目录
npm run test
npm run build
# 仓库根目录
api/.venv/Scripts/python.exe scripts/contracts.py --check
api/.venv/Scripts/python.exe scripts/verify_e2e.py
api/.venv/Scripts/python.exe scripts/release.py check
```

浏览器脚本使用独立SQLite、明确测试输入与关闭的外部Provider。全新Git克隆缺少忽略的版本文件时生成标为test的真实提交身份，结束只清理本次文件，不覆盖已有发行身份。真实地图验证另运行`verify_r1_live.py --execute --output 报告路径`；会使用实际地图额度，不在普通CI自动执行。模型实测另行授权和验收。

PostgreSQL测试使用专用localhost数据库voyaura_r1_test，禁止指定生产库。可用`docker compose -f infra/compose.r1-test.yml up -d --wait`建立本机测试容器，连接URL见该文件（口令仅供隔离测试）；设置VOYAURA_TEST_POSTGRES_URL后运行`api/.venv/Scripts/python.exe scripts/verify_postgres.py`。脚本升级迁移并执行Agent/Trip真实HTTP数据库测试；Provider仍为明确替身。

本机依赖镜像曾返回403，独立R1环境复用了已验收R0的公共依赖文件，未复制配置/数据；新机安装和GitHub CI结果分别报告。

## 边界

核心规划支持1—4天、最多12候选。费用仅景点已知下界，住宿/餐食/往返/预约未完整核实。正式Trip confirmed表示用户已保存；核实状态独立保留conditional，不代表实际到访。

活动支持日期、顺序、停留、移除和补回已有候选；不是任意文本虚构新地点。改动引入的缺失交通如实标未知，需本次授权补查。已存版本不可变，修订草案不修改正式行程，确认后同事务更新；冲突409不覆盖新版本。

多人账号、真实模型/影像、真机定位和线上生产栈单独验收。城市接驳工具原有更大范围的模型研究预览，不代表核心4天求解已经扩大。

Linux图片标题渲染需安装fonts-noto-cjk，或设置VOYAURA_IMAGE_CAPTION_FONT_PATH。CI与API容器已声明依赖；本机未执行Docker镜像构建。完整验收见docs/r1/VALIDATION.md。
