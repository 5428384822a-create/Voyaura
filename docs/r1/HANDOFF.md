# R1 当前接续状态

基线r0.1.0-rc.2/3d81dec；工作分支codex/r1-trip-workflow。R0标签、分支和本机发行包保留。协作仓库为5428384822a-create/Voyaura，原Listen167仓库无写权限，main与服务器未改。

## 已实现

- 主工作台对话→需求比较→主动应用表单，不在生成阶段再次静默解释覆盖；1—4天/12候选限制。
- 活动级日期、顺序、停留、移除和补回候选；未知路段不自动外呼；本次授权后补查交通。
- 确认同事务生成Artifact、正式Trip和版本；列表/详情/历史、GET恢复、继续修订、并发409。
- 共享API契约、功能/状态/数据/变更材料、隔离浏览器、PostgreSQL脚本和CI。

## 代码位置

- API：api/app/agent/workflow.py、trip_projection.py、service.py与routers/agent.py、trips.py。
- 数据：models.py与agent/models.py；迁移0016_trip_workflow。
- 页面：AgentWorkspace.vue、AccountHomeView.vue；复用ActivityEditor.vue、TripLibrary.vue；API适配web/src/api。
- 契约：contracts/openapi.json、scripts/contracts.py；接口语义见INTERFACE_GUIDE。
- 验收：api/tests/test_trip_workflow.py、test_migrations.py、web/e2e/trip-workflow.spec.ts及现有回归。

## 实际验证状态

已通过151项后端、48项PostgreSQL集成、93项前端、Ruff/契约/生产构建。GitHub浏览器28项、web、PostgreSQL18已通过；Linux API字体环境已补齐，最终CI状态以Actions为准。真实高德10项检查通过，7站5段交通、同Trip第2版及不可变历史通过。详见VALIDATION。

PostgreSQL17.6为本机隔离测试，CI配置18；本机中文路径通过临时ASCII目录联接运行，测试日志/配置不提交。Provider替身不计入真实地图验收。首次真实跨天编辑触发23:30超时，保存被正确阻止；显式恢复后已完成真实确认保存与修订。

## 后端接续优先级

1. 审查本轮事务/版本/迁移和OpenAPI，使用独立分支运行相同验收；不要在生产库直接试脚本。
2. 核对实际服务器commit、配置、权限及数据库版本，安排生产迁移/备份/回退。
3. 后续扩展日期开放/预约、全程预算、锁定、任务取消和Place/Visit/Event；详见R0全工程路线，均未冒充本轮成果。
4. 模型和影像真实凭证、JS导航、真机、多人账号与媒体生产栈继续单列验收。
