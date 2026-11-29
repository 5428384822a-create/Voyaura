# Voyaura R1 · 协作开发中

当前开发入口：[R1团队接续](docs/r1/README.md)；协作方式：[CONTRIBUTING](CONTRIBUTING.md)。R1尚未验收；R0稳定标签保留。下面的运行说明来自R0基线，R1独立运行入口完成后更新。

# Voyaura R0 · 独立候选版本

本目录包含可编辑源码和独立运行工具，来源于b22d9f7。R0先完成可信发行基础与现有规划闭环，不新增完整Trip、多人、语音或轨迹功能。

## 首次运行

要求Python3.12和Node24 LTS（当前本机Node25可构建，但部分开发依赖有engine提示）。

```powershell
python scripts/install.py --dependencies-only
api/.venv/Scripts/python.exe scripts/release.py prepare --release r0.1.0-rc.2
npm --prefix web run build
api/.venv/Scripts/python.exe scripts/r0_runtime.py start
```

源码包没有.git时无需prepare，直接使用随包已构建版本；先执行 `python scripts/release.py verify` 校验文件，再安装依赖并start。Python3.14不在安装脚本支持范围，使用Python3.12或uv指定3.12。

默认网页 http://127.0.0.1:5198/，API http://127.0.0.1:8030/docs。首次start创建本目录.local下的新SQLite档案与随机访问令牌，不读取原项目私人数据。令牌在.local/access-token.txt，本机查看并输入连接窗口，不写入URL。

配置地图可在首次start显式传入 `--map-config-file 本机配置文件路径`，仅使用其中VOYAURA_AMAP_WEB_KEY和VOYAURA_AMAP_WEB_PRIVATE_KEY。工具只记住文件路径，不复制密钥；分享包不会携带该路径或配置。配置Key不等于授权：生成前仍需勾选本次查询。模型/影像在默认profile中关闭。

停止：`api/.venv/Scripts/python.exe scripts/r0_runtime.py stop`；状态：同脚本status。仅操作本副本登记的进程。

## 验收与版本

- `GET /version.json` 是前端身份，`GET /api/v1/version` 是后端身份。
- `python scripts/release.py check`比较两者并检查API存活，不等于所有外部服务就绪。
- `api/.venv/Scripts/python.exe scripts/verify_r0_live.py --execute --output 验收报告路径` 执行明确的真实高德验收，需求标明是测试计划，模型和影像关闭，不记录实际到访。
- 该验收检查真实地点与路段、未知项、编辑后旧确认拒绝、明确保存、幂等、恢复以及保存计划不点亮城市；失败会真实报告，不填样例冒充成功。

## 可带走的发布包

提交并prepare、build后运行 `python scripts/release.py package --output 新的ZIP路径`。包内含源码、静态构建、锁文件、配置模板和R0文档，不含.git、.local、数据库、私密配置、令牌、依赖和历史图册。解压后verify可逐文件校验。

此包是本地候选，线上部署和真实多用户、媒体生产环境另行验收。详细范围与接口见docs/r0；实际结果记录在R0外层“验收证据”和“交付材料”，不能把历史测试数量当本次结果。
