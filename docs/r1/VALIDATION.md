# R1 本地与共享环境验收

R0保留r0.1.0-rc.2/3d81dec。R1业务实现提交0cb1b51535438143716d39d480264e51897d48a9；后续提交补资料和CI/容器字体依赖。真实地图摘要附业务源码SHA256，可核对代码是否变化。

|验证|已观察结果|证据/范围|
|---|---|---|
|Windows后端|151通过|独立SQLite，含真实迁移、权限、版本、幂等、发行检查|
|Windows前端|93通过|单元/组件，显式替身不算外部联调|
|PostgreSQL17.6|48通过|专用localhost库，真实FastAPI/SQL；Provider为明确替身|
|浏览器|28项在GitHub0cb1b51一次通过|实际Chrome/HTTP/独立DB；其中包含本地测试输入，无在线Provider调用|
|设计补验|本机6项通过|六页五屏宽、200%文字、开发演练入口位置；不代替真机|
|类型/构建/契约|通过|Vue TypeScript、Vite/PWA、Ruff、实际OpenAPI一致性|
|真实高德|10项检查通过|7站5段交通；两次确认保存同一Trip，冲突阻止/显式恢复、历史/幂等/不点亮城市|

GitHub0cb流水线的web/browser/postgres-migrations成功；api有147通过、4项旧旅行印记测试因Linux缺少中文字体失败。没有跳过这些测试：后续CI与Dockerfile补fonts-noto-cjk，当前提交的完整结果见[GitHub Actions](https://github.com/5428384822a-create/Voyaura/actions?query=branch%3Acodex%2Fr1-trip-workflow)。容器镜像在本机未构建，不把字体安装配置等同生产部署已验收。

真实地图摘要：[live-summary.json](evidence/live-summary.json)。原始首次跨天编辑导致23:30结束，确认正确返回409；验收脚本显式恢复布局后继续。不是自动声称模型自行解决了冲突。最终仍conditional，开放/完整费用/预约未知；图面是非导航坐标示意。

本机完整JUnit、实际截图、真实高德调用记录与发行校验在独立R1外层验收证据目录；测试与真实Provider分开。不上传访问令牌、数据库、原私人照片或本机服务配置。

执行命令见根README。普通CI不调用真实模型、地图、影像；需要自己的凭证和明确授权。GitHub当前提交的完整检查通过后，团队才把该提交作为共享候选；线上、媒体栈、JS导航、真实模型、真机、多账号继续单列验收。
