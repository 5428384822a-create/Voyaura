# R1 团队接续入口

工作分支codex/r1-trip-workflow；基线r0.1.0-rc.2/3d81dec。R1统一交付前后端闭环。

1. [功能和验收](FEATURES.md)：本轮承诺行为。
2. [流程与状态](FLOWS_AND_STATES.md)：确认、版本、失败与恢复。
3. [数据关系](DATA_MODEL.md)：run/artifact/trip/version与迁移。
4. [接续状态](HANDOFF.md)：实现位置、验证结果和待办。
5. [接口与分工](INTERFACE_GUIDE.md)：具体输入输出、错误与前后端责任。
6. [变更记录](CHANGELOG.md)：业务与接口变化。

contracts/openapi.json来自实际FastAPI；生成/核对脚本与接口一起维护。前端适配web/src/api；后端api/app；测试api/tests与web/e2e。

R1本地核心闭环已验收，线上尚未部署。实际结果见[验收说明](VALIDATION.md)，共享环境状态以当前提交GitHub Actions为准。R0结果见[验收摘要](../r0/FINAL_ACCEPTANCE.md)。协作见根CONTRIBUTING，运行见README。
