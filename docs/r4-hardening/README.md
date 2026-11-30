# R4运行加固

起点`r4.0.0-rc.1 / a6e2f22`，分支`codex/r4-release-hardening`，独立目录`Voyaura_R4_Hardening_20261130/source`。原R4、R3、原项目及线上保留。下一步账号已获用户授权，但必须从验收后的加固标签另开分支；R5暂不开发。

本轮交付维护写入门禁、Worker暂停/恢复、关联数据库/媒体/Provider文件完整备份与新资源恢复、恢复副本删除隔离、依赖故障和积压可观察、运行工具与验证。主要产品页面保留原有品牌及功能，技术运维信息仅在私有接口/CLI中提供。

- [实现与接口](DATA_AND_API.md)
- [运行、备份、恢复与发布](RUNBOOK.md)
- [验证记录及剩余限制](VALIDATION.md)
- [后续账号交接](ACCOUNT_HANDOFF.md)
- 代码：api/app/maintenance.py、backup.py、media_lifecycle.py、routers/system_status.py；CLI：scripts/operations.py、monitor.py、verify_hardening_live.py。
