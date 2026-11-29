# R2 接口与前后端联合开发手册

真实接口快照：`contracts/openapi.json`，由 `scripts/contracts.py` 从FastAPI生成并由CI核对。所有接口均继承现有单所有者Bearer权限；username不构成授权。接口路径以下省略`/api/v1`。

## 实际记录

`GET /trips/{trip_id}/records?limit=20&offset=0` 分页返回本次旅行的记录；`unlinked=true`仅返回同城未关联记录。字段包含trip_id、稳定place_id/快照、occurred_on、time_precision、timezone、local_time、revision及provenance。

`GET /trips/{trip_id}/records/{record_id}` 用于记录回源。跨旅行/跨用户ID不可读取。

`POST /trips/{trip_id}/records/preview` 示例：

```json
{
  "client_request_id": "每项操作生成的UUID",
  "operation": "create",
  "expected_trip_revision": 1,
  "title": "江边的日落",
  "body": "用户亲自输入的经历",
  "occurred_on": "2025-01-02",
  "time_precision": "date",
  "local_time": null,
  "mark_city_visited": true
}
```

示例UUID说明是占位说明，实际调用须传有效UUID。日期须为真实发生日期，不能把示例当作用户数据。可提供当前计划的stop_id关联地点；验证行程版本后保存稳定地点快照，不外呼。

预览不写入记忆/城市。返回内容、地点、城市点亮影响、删除/修改影响、10分钟确认token。`mark_city_visited=true`必须在最终界面对应明确的用户确认，不能默认勾选；如城市此前已点亮则无新增城市操作。

`POST /trips/{trip_id}/records/confirm` 接受`{draft: 原样预览请求, confirmation_token: 预览返回值}`。内容、操作、用户、旅行、版本和有效期均绑定；变更后重新预览。

- update：需要record_id、expected_revision及完整标题/正文/日期/精度。只更新本次旅行的记录。
- link：需要record_id、expected_revision，仅关联同城未关联记录；不推测旅行归属、不修改原正文/时间。
- delete：需要record_id、expected_revision，预览后主动确认；媒体仍存在时拒绝删除，先在城市记忆走媒体删除确认。不级联销毁已保存故事副本。
- 一个用户的请求UUID不能复用于不同操作/内容；重复请求不重复建档。重试创建时若记录已删，不从操作日志复活正文。
- date精度的occurred_at返回null，local_time返回null；只展示日期。minute返回时区/当地时间；夏令时不存在/重复的分钟被拒绝，可改记日期。旧数据为legacy_datetime，保留原精度，不冒充设备核实。

## 旅行故事

`POST /trips/{trip_id}/story-drafts`：

```json
{
  "client_request_id": "有效UUID",
  "memory_ids": ["已选记录的有效UUID"],
  "source_revisions": {"已选记录的有效UUID": 1},
  "allow_memory_access": true,
  "goal": "整理我选中的这次旅行记录"
}
```

必须逐条选择1—40条，版本map须与IDs完全一致，授权只覆盖本次读取。越权/跨旅行404；来源版本变化409；超16000字422，均不静默忽略或截断。范围取决于选定的实际记录，独立于规划1—4天及计划日期。

返回AgentRun。工具轨迹包含本次读取的记录IDs、数量和`sent_externally=false`。本轮为本地整理，未调用模型、不识别照片。

复用现有Agent接口：

1. `PATCH /agent/runs/{id}/draft`，expected_revision+title/story_body；旧确认失效。用户编辑后仅保留整篇来源关系，不伪造新的逐段引用。
2. `POST /agent/runs/{id}/confirmation`，读取保存摘要和内容摘要。
3. `POST /agent/runs/{id}/confirm`，主动确认、知悉未核实条件；Agent、Artifact、TripStory、StoryVersion在同事务保存。
4. `POST /agent/runs/{id}/revision`，从当前已存旅行故事建立修订草案。旧版本保持不变；若其他分支先保存，后续确认409，不能覆盖新版本。

`GET /trips/{id}/stories` 分页读取当前故事列表；`GET /trips/{id}/stories/{story_id}/versions` 分页返回历史、run_id、来源current/changed/deleted。正文通过原Agent GET恢复。

RunOut新增saved_story_id/revision和base_story_id/revision。旧城市故事仍可读；旧入口同样逐条选材。未选素材不读取私人正文，返回需补充状态；原材料超限会明确拒绝。

## 错误与恢复

409版本冲突：保留本地文字，先明确选择刷新，重新核对内容；不能自动覆盖。

网络/服务器未知失败：本页sessionStorage暂存未确认请求，显示重试同一请求，刷新后仍可恢复；成功后清除，退出私人档案时清除。纯前端响应丢失无法证明后端未执行，必须依赖幂等。

来源修改或删除：未保存故事读取/确认时撤回旧草案正文，重新选择当前材料；已保存的独立副本保留，并显示来源状态。原记录编辑不能悄悄改变已保存故事。
