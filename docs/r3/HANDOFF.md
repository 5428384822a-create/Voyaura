# R3 可共享协作交接

协作主入口本文件、DATA_AND_API和真实OpenAPI快照；共享仓库5428384822a-create/Voyaura，Listen167/Voyaura保留为upstream。R3以R2标签开分支，不合并main、不向服务器发布。后续从验收的R3标签另开分支，避免移动R0/R1/R2标签。

| 领域 | 已交付代码 | 后续开发约束 |
|---|---|---|
| 前端记录媒体 | RecordMediaPanel、TripMemoriesView、现有上传/删除/风格弹窗 | 只取本Trip/记录，不从城市混入素材；保留确认、取消和真实进度 |
| 后端媒体 | media_uploads、record_media、media_lifecycle | 扫描前不公开；source/content hash分开；不覆盖原始字节冒充原件 |
| 后台任务 | durable_worker、job_leases、media_worker、image_worker | 数据库是事实源；Redis不承担唯一调度；失租约停止写结果 |
| 模型 | image_jobs、comfy_tasks、infra/workflows/r3-sd15-img2img.json | 单张授权；先持久化任务ID；恢复只查询原执行，未知不自动重发 |
| 删除 | ObjectCleanup、MediaMutation、ImageJobMutation | 对象/Provider清理失败保留意图，不先删业务行后假报成功 |
| 契约/数据 | contracts/openapi.json、0018_reliable_media | 同分支更新迁移、类型、状态、文档及测试；不靠聊天记录获取接口 |
| 验收 | test_media_workflow、r3-media.real.spec、verify_r3_live | 单元替身与真实Provider分开；新隐私路径必须真实字节验证 |

后端可以直接按已运行路由和契约接入生产服务；前端变更若影响字段、状态或操作边界，先修改同分支契约与对应验收，再交接，不再另发一份很快过时的接口截图。CI覆盖常规代码/迁移/浏览器，GPU/扫描实际证据随R3交付附上。

建议下一轮R4优先：真实规划的费用完整性与日期开放/预约、长任务运营/结果核对工具、真实服务监控与备份恢复；其次才扩大模型效果和多模型选择。照片理解、模型文字写作、多人账号应单独立项，不能默认包含在现有按钮的能力中。CodeArts需由实际使用者执行并留证，本轮没有伪造码道提交或调用记录。
