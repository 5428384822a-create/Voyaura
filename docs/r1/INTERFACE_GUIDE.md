# 接口与前后端分工

唯一机器契约：contracts/openapi.json；从实际FastAPI生成，`scripts/contracts.py --check`阻止漂移。字段类型不代替业务语义，本文件和FEATURES一同更新。

|接口|输入/输出重点|前端责任|后端责任|
|---|---|---|---|
|POST /agent/requirements/preview|message/current/本次模型授权；proposed/changes/source/warnings|比较并主动应用到表单，生成使用可见字段|校验4天/12候选、来源与未支持项；不自动生成|
|POST /agent/runs|RunCreate；RunOut|生成、失败与恢复，保留条件|真实工具、快照和独立检查|
|PATCH /agent/runs/{id}/draft|expected_revision及activities完整布局|日期/顺序/时长/移除/补回；取消不提交|候选存在/唯一/天数、时间传播、必去、冲突与旧确认失效|
|POST /agent/runs/{id}/routes/refresh|expected_revision/allow_external|单独授权、加载、真实失败|仅补缺失路段，保留查询时间和错误；不伪造核实|
|POST /agent/runs/{id}/confirmation、confirm|版本/摘要/期限/未知确认|先核对，再主动保存|确认与Artifact/Trip/版本同事务、幂等、所有权|
|GET /trips、/{id}、/{id}/versions|分页、当前版本/来源/核实状态、历史任务|我的行程/详情/历史，打开仅GET|只返回当前用户数据，保留旧draft兼容|
|POST /agent/runs/{id}/revision|新client_request_id、expected_revision；新草案|继续编辑，失败重试复用请求号|不可变旧版本、Trip基线、确认并发控制|

activities为完整布局数组，数组内同日出现顺序为游览顺序；每项candidate_id/day/stay_minutes。新地点须先进入已有候选池；不能从该接口提交虚构坐标。JSON示例：

```json
{"expected_revision":2,"activities":[{"candidate_id":"amap:真实返回的POI编号","day":1,"stay_minutes":90}]}
```

这是字段示例，不是可以直接当真实地点执行的验收输入。实际候选应来自当前run.result.candidates。

401未连接；404/403所有权/授权；422字段或支持范围；409草案版本、Trip基线、旧确认或幂等冲突。新字段要么实际参与，要么明确未支持，不能只加标签。视觉改动通常不变更接口；增加锁定/费用口径等业务语义须共同评审并更新测试。
