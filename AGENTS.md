# R0 工程规则

- 本副本位于独立R0目录，功能/视觉基线b22d9f7，分支codex/r0-release-foundation。原桌面项目、其他工作目录与线上部署不修改。
- R0范围为开发准备、版本识别、现有规划授权边界、独立运行、真实地图验收与发布包；不提前扩展Trip、多人账号、语音或后台轨迹。
- 保留Vue/FastAPI/PostgreSQL/Redis/MinIO架构；本次独立SQLite档案只用于本地R0候选，不声称生产数据库验收。
- 原配置如需使用只读取明确指定的地图项，经进程环境传入；不复制私人数据库、照片、访问令牌或模型密钥。高德使用须由任务/界面明确授权，模型和影像默认关闭。
- 模型文本、用户提供资料、测试夹具、真实Provider返回分别记录。未知开放、费用和交通仍保持未知，不伪造成功。
- 确认绑定用户、版本、摘要与期限；保留幂等。计划保存不点亮城市，Agent Artifact不冒充正式Trip。
- 所有截图、JUnit、日志、DB、凭证、依赖放.local或R0外层证据目录；不提交私密材料。发布包只包含已提交源码、构建、模板和必要文档。
- 只停止本副本启动且PID创建时间匹配的进程；原5174不停止。默认R0网页5198/API8030。
- 不委派子智能体；Codex记录不冒充CodeArts。不得自行合并远程主分支、购买服务、公开部署或提交比赛。
- 变更后运行有意义的组件/API测试、ruff、类型与生产构建、隔离浏览器流程；真实Provider和测试替身结果分开。
- 验证：api中 .venv/Scripts/python.exe -m pytest -q 和 -m ruff check app tests；web中npm run test/build；根目录运行scripts/verify_e2e.py。
- 版本：scripts/release.py prepare生成同一身份；构建后check比较前后端；package要求干净提交；verify逐文件核对哈希。没有版本文件必须显示unversioned。
