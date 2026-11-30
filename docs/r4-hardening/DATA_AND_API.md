# 实现与接口

## 维护门禁

`maintenance_control`记录running/draining/paused；`api_write_leases`记录接收中的API写入。每个带鉴权的非GET/HEAD/OPTIONS请求先通过同一维护行原子接收，获得60秒自动续期租约。draining拒绝新写入，已接收请求及已入库任务可结束；paused停止新的Worker领取。租约续期失败后，过期请求的后续数据库提交被拦截，不能在备份后突然写入旧请求。

进入paused须满足API写入、未完成媒体、queued/running/unknown图像任务、未完成正式删除和所有任务租约均为0。unknown必须先按证据核对，不因维护而改成已取消。待过期的签名上传暂存清理不作为永久业务资料备份；恢复只保留清理意图，不备份已经授权丢弃的原始上传字节。

维护通过本机CLI操作，不新增浏览器运维按钮。GET仍可读取已完成资料。SYSTEM_MAINTENANCE返回503与可重试文案，浏览器保留未应用输入。正常停止会先排空，无法排空则保留服务并说明；`--force`仅停止当前目录身份匹配的进程，但可能留下需核对任务。只有本次正常停止创建且修订号一致的暂停标记，重启才自动恢复；人为维护/恢复暂停不自动取消。

## 备份与新实例恢复

调用者须明确确认备份包含私有资料；源实例先维护暂停。SQLite用backup API，PostgreSQL用原生pg_dump custom；保存所有业务表、行程/记录/故事/版本和引用的私有内容/缩略图/成功作品，另存当前任务UUID对应的受管Provider文件。服务配置和云端密钥不在备份；备份数据库本身包含用户资料，必须按私有文件保管。

每文件记录长度/SHA256，业务表形成稳定摘要；备份前后业务摘要与维护修订一致，写入flush/fsync后才原子生成manifest.json。没有manifest或摘要不匹配的目录不能恢复。manifest摘要须独立保存；这用于损坏校验，不能代替备份来源可信性或加密。

恢复只允许同类数据库的新目标（SQLite新文件/PostgreSQL空数据库）、不存在的新桶和新Provider目录。先校验全部文件/越界路径/摘要，再恢复；Provider原目录与新目录禁止重叠。`restore_binding`绑定恢复桶/endpoint/Provider目录；未完成时status=restoring，API读取与恢复启用均被阻止；全部核对后为verified并继续paused，必须由维护者复核后显式resume。错误配置不能误用原存储。

恢复副本保留原任务来源，但标记原Provider历史已脱离；副本删除仅影响新桶/复制文件，不向原ComfyUI删除历史。备份不代表复制或启动模型服务/模型权重；新实例继续创作需独立配置真实Provider。未来账号会话恢复时必须失效，不让备份恢复出旧在线会话。

0020_maintenance新增门禁/绑定表；0021_restore_completion补完整性状态。R3/R4已有旅行、媒体、来源和版本不改写；恢复保护不允许直接降级丢弃。

## 私有可观察性

GET `/api/v1/system/readiness`保留依赖检查，并返回maintenance_mode；维护时status=maintenance，依赖故障为degraded。GET `/system/operations`返回媒体/图像/清理状态计数、最老待处理时长与注意/积压告警，不包含行程正文、文件地址或凭证。

`scripts/monitor.py`从两个私有接口采样，写入本机JSONL告警，超过2MiB轮转一份。没有发送邮件/聊天消息，也未接外部告警平台。`/health`继续只代表进程存活。

MinIO普通请求使用明确连接/读取超时且不自动重试；就绪检查独立短超时，避免存储断开让状态查询长时间挂起。Redis就绪检查显式关闭客户端资源。
