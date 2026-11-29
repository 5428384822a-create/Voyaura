# R2 开发接续

基线a5f21e4/r1.0.0-rc.1；分支codex/r2-trip-memories；功能与界面提交`5dfa219158efbc66eadfb82177a06cb64b0bb78a`，最终标签见交付报告。

## 本轮已实现

具体旅行实际记录、日期/分钟与时区、稳定地点、预览/明确确认、同城多次旅行、旧记忆主动关联、幂等/并发保护；故事逐条选材、来源版本、本地整理、编辑/回源、私人确认保存、历史/修订及失败恢复。原计划与到访分开，城市点亮不自动发生。

## 代码入口

- 实际记录：api/app/trip_records.py、record_schemas.py、routers/trip_records.py。
- 故事：api/app/trip_stories.py、routers/trip_stories.py；复用agent/service.py确认及来源保护。
- 数据：models.py的CityMemory/MemoryPlace、memory_models.py的TripStory/StoryVersion；迁移0017_trip_memories。
- 前端：TripMemoriesView.vue、api/trip-memories.ts、styles/trip-memories.css；StorySourcePicker复用于旧故事入口；TripLibrary、Account、任务历史保留具体旅行上下文。
- 协作：contracts/openapi.json、INTERFACE_GUIDE、MIGRATION_AND_PRIVACY、ACCEPTANCE、RUNBOOK、QUALITY_REVIEW。
- 测试：api/tests/test_trip_memories.py、test_migrations.py及R1回归；web/e2e/trip-memories.spec.ts和组件/导航用例。

## 验证与后续

本地171后端、99前端、68 PostgreSQL、完整浏览器36项及最终页面补验8项通过；不相加充当功能数量。共享CI按本分支重新执行，最终远端状态以当前Actions及交付报告为准。

后端接续首先复核本分支的数据/接口/迁移与权限，在自己的隔离环境执行同样用例；不要根据最新截图猜字段，API变更与前端同分支同步。生产发布另审数据库备份、来源、配置、鉴权、对象存储、监控及回退。0017不允许直接丢表降级。

下一产品方向可接R3真实媒体链路；真实模型写作需另行授权、Provider适配和实测。完整预算、餐食住宿、开放预约、锁定/可靠取消等仍保留工作卡。未合并main、未改服务器，R1/R0原目录和标签保留。
