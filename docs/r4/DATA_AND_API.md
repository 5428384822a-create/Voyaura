# R4 接口、数据与状态

## 行程费用与日期资料

沿用 POST `/api/v1/agent/runs` 与 PATCH `/api/v1/agent/runs/{id}/draft`，新增：

| 字段 | 口径 | 校验 |
|---|---|---|
| party_size | 同行人数，用于金额乘数，不推断家庭/敏感身份 | 1–20 |
| budget_yuan | 全程人民币预算；PATCH 显式 null 表示清空 | 非负、有限数 |
| expenses[] | category、label、unit_amount_yuan、quantity、per_person、basis、note | 最多40条；单价最多2位小数；数量1–1000 |
| not_applicable_categories[] | 用户主动确认本次不涉及的市内交通/住宿/餐食/往返分类 | 不可与费用行冲突；门票不能整体排除 |
| start_date | 重新核对出发日期 | 必须是日期；变更后不复用别日开放资料 |
| venue_rules[] | 具体 candidate_id + valid_on 的人工核对记录 | 最多48条；候选必须属于当前任务；同地点同日期不重复 |

venue_rules 支持 closed、最多8段 intervals、ticket_price_yuan、reservation、source_url、checked_at、note。来源链接为不含账号密码的 HTTP/HTTPS 引用，最多1000字符，后端**不会自动抓取**。checked_at 必须含时区、不得明显在未来；超过7天则陈旧，票价变未知，预约不再当已核对。该7天仅是本版工程规则，不能保证官方信息七天内不变化；出发前需再核对。

预约状态：unknown / required / user_confirmed / unavailable / not_required。其中 user_confirmed 只表示用户自行确认；系统没有实际订票。closed 和 unavailable 引发安排冲突。required 保留待办理提示；未核实信息只能在用户明确知悉后保存条件草案。

今日高德开放信息仅适用于查询时上海日期。跨午夜的前一天规则可提供次日尾段；跨夜开放不代表支持跨夜旅行日程（每日行程仍为当天起止）。当前日期闭馆优先于前一天尾段。多段开放包含午休等间隔，不允许把两个时段拼成连续开放。

## 结果与保存

`result.validation.costs` 包含 currency=CNY、party_size、known_total_yuan、unknown_item_count、coverage、items、missing_categories、budget_status、remaining_yuan 与 disclosure。

- 门票按每人单价×同行人数；其他费用按单价×数量，per_person=true 时再乘人数。
- null 是未知，0 才是明确填写的免费。缺少完整分类也算未知；不得以景点费通过声称全程预算通过。
- budget_status：not_set / over_budget / incomplete / within_declared。within_declared 只说明按人工已填费用计算未超预算，并非实时报价或外部预订保证。
- 旧 `unknown_cost_count` 继续仅统计未知门票数以兼容旧客户端；完整未知数读取 costs.unknown_item_count。
- 每个 stop.assurance 保留适用日期、核对状态、开放区间、预约状态与来源。人工来源始终 user_provided；高德地点已核实不代表票务已核实。
- 修改触发 revision 增加、旧确认失效；确认准备和最终保存都会重算时效。时效跨过有效期返回409 PLAN_EVIDENCE_STALE，必须重新检查。
- 正式 Trip 的 requirements_snapshot、AgentRun/SavedArtifact 与 TripVersion 保留费用和原始核对记录；关系投影的票价/开放区间取对应日期。人工日期证据写入 ItineraryEvidence，confidence_status 仍 unverified。
- 保存不产生实际到访；旧快照不可变。R3历史任务没有新费用结果时保留旧展示，不自动迁移成完整预算已核实。

## 未知图像任务结束跟踪

新增 POST `/image-jobs/{id}/close-preview` 和 `/close-confirm`。仍要求 owner 身份与对象所有权，最终确认在行锁内执行。

只允许 unknown、无本地工作租约、非删除中的本机 ComfyUI 任务。先 GET queue/history；仍在执行、已发现图片输出、服务不可达、返回结构异常均不能关闭。

以下任一证据才能进入确认：Provider 明确报告失败；持久资料证明只进入上传阶段且未提交工作流；登记的本机 PID+创建时间证明原进程已被替换且当前服务无该在途任务。查不到历史本身不构成证明。

预览生成120秒签名确认，绑定 owner、job、updated_at 与当前证据；用户主动 acknowledge 后才改为 closed。保留 closure 原因/原错误/操作人/时间。closed 表示结束跟踪，不是成功、不保证从未生成，也不会重新 POST prompt。随后可进行已有删除影响预览/确认。reconcile 不得重置仍存在的工作租约。

## 服务就绪与迁移

GET `/api/v1/system/readiness` 私有接口检查 DB、Redis、MinIO、图像服务及两个 Worker 心跳。35秒无新心跳为 stale_or_missing；Redis故障显示 degraded，数据库持久任务不会因此被宣称丢失。/health 仍只是轻量存活检查。配置地图密钥不代表地图查询一定成功。

0019_worker_status 仅新增 worker_heartbeats，不修改 R3 行程/记录/媒体。费用/日期保存在现有 JSON 快照，无需重写历史数据。升级前停止本实例 API/Worker 并备份；保留 R3 实例，不对其数据库直接降级。
