# Voyaura R1 工程与协作规则

- 基线3d81dec/r0.1.0-rc.2；分支codex/r1-trip-workflow；独立R1目录。不改原桌面、R0数据/标签/发行包或线上。
- 协作仓库5428384822a-create/Voyaura，Listen167/Voyaura作为upstream。不得自动合并main、部署或提交比赛。
- R1统一交付：需求确认→真实规划→活动编辑→检查→明确确认→正式Trip→列表/恢复/修订。内部小提交，未联调项不标完成。
- 保留Vue/FastAPI/PostgreSQL/Redis/媒体架构及现有品牌；不扩展多人注册、照片理解、后台轨迹和支付。
- 计划不等于到访；Trip confirmed只表示用户确认保存；verification_status独立表达核实程度。未知费用/开放/交通不转为0。
- 复用已存POI/路线快照；新外部调用须本次明确授权。模型/影像默认关闭。替身和真实Provider证据分开。
- 正式Trip投影、版本、Agent确认同事务；乐观并发409；旧确认失效；请求幂等；保留历史快照。
- 接口、contracts/openapi.json、功能卡、状态/数据说明、变更记录和有意义的测试同分支更新。后端入口docs/r1/README.md。
- 不提交.local/.env/数据库/凭证/私人媒体。只停止本目录登记且PID创建时间匹配的进程。R0/5174服务不停止。
- 不委派子智能体。Codex操作不能冒充CodeArts使用。
- 验证：api中.venv/Scripts/python.exe -m pytest -q和-m ruff check app tests；web中npm run test/build；根scripts/verify_e2e.py；接口快照、SQLite/PostgreSQL迁移、真实地图分别记录。
- 本地通过不表示线上已验收。每轮更新PROGRESS.md和docs/r1/HANDOFF.md。
