# R3 数据与接口契约

## 入口与职责

`GET /trips/{trip_id}/records/{record_id}/media` 返回严格属于当前用户、具体 Trip 和具体记录的媒体与任务；跨旅行/跨所有者返回 404。上传和删除沿用 `/cities/{adcode}/memories/{memory_id}/media/...`，校验 owner/city/record，不依赖城市是否点亮。打开列表只读取，不触发生成。

上传顺序：`upload-preview` → 用户确认 → `upload-intents` → 浏览器 PUT 签名地址 → `/{asset_id}/complete` → `/{asset_id}/status`。任务入库后即可由 Worker 发现；Redis 仅唤醒。前端进度条来自实际传输字节；扫描和模型不伪造百分比。

创作顺序：`GET /image-styles`（已配置不等于在线探活） → `POST /image-jobs/preview` → 用户核对 → `POST /image-jobs`。最后一步必须带 `allow_source_processing=true`，否则 422；每次只授权一个 source_asset。`client_request_id` 幂等。`GET /image-jobs`、`GET /image-jobs/{id}` 用于历史和恢复。`POST /image-jobs/{id}/reconcile` 只重新查询原 Provider 任务，不提交新 `/prompt`。

## 媒体

- `pending → processing → ready | failed`；只有 ready 且 scan_status=clean 且未删除的内容可签发预览/源图地址。
- `upload_storage_key` 指原始上传暂存；`storage_key` 指处理后隐私副本，两者不混用。
- `source_sha256/source_byte_size` 为本次实际上传字节；`content_sha256/byte_size` 为处理后内容。新照片、视频保留去元数据副本，分别生成 WebP 预览。
- `retention_policy=sanitized_only` 为新上传；`legacy_processed` 为历史文件，原始字节哈希缺失时保持 null。
- `original_cleanup_status=awaiting_expiry` 表示已尝试删除，但仍需等待签名 PUT 地址到期后二次核对；`deleted` 才代表最终清理完成。不能将立即删除视作撤销签名 URL。
- 历史 ready/not_scanned 文件保留记录、显示待处理元信息，不签发内容地址或冒充已扫描。

## 模型

`queued → running → succeeded | failed | unknown`。超时、提交后进程中断、服务重启且无 history 等不能证明失败，进入 unknown。未知状态不自动重试生成，用户可查询原任务；查不到时保留待核对，由维护人员核对服务记录。

`source_snapshot` 保留授权、asset/record/trip、记录版本/日期/时区与源图内容哈希；`provider_job_id` 在提交网络请求前持久化。真实 ComfyUI 使用本任务 UUID；服务本身不保证相同 prompt_id 去重，Worker 接管只能 GET history/queue。Provider 元数据保存本次实际工作流及 SHA256、模型名、输入输出文件路径；最终保存 output_sha256。

`high/balanced` 实际设置 KSampler denoise=0.35/0.60，种子由任务 UUID 派生；固定工作流最长边512，20步。风格是提示词配方，不代表额外加载了风格 LoRA，也不保证人物身份或所有风格效果。

## 可靠执行和删除

MediaAsset/ImageGenerationJob 行是持久任务源；条件 UPDATE 原子领取，180秒租约、10秒心跳、最多3次自动领取。耗尽后媒体明确失败、创作结果待核对，不永久转圈。意外错误被记录；失去租约的进程不再写完成状态。

ObjectCleanup 保存目标、对象 keys、Provider 自有文件/任务 ID、删除幂等号、租约、状态和错误。所有对象及本地 Provider 的本次文件/历史清理成功后才移除业务行并登记成功 mutation。部分失败返回 503、保留删除意图及可重试入口，不假报删除成功。删除进行中停止签发新内容 URL；此前签发链接在存储文件移除前仍可能有效。

关联创作 running/unknown 或媒体 processing 时拒绝删除。删除源图需先展示关联作品数和影响；保存故事是独立文字副本，继续保留。执行历史只删除明确的任务 ID，绝不全局清空 ComfyUI。
