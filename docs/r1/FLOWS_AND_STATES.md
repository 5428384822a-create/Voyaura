# 流程与状态

任务状态沿用running/needs_input/awaiting_confirmation/confirmed/failed。

需求提议供审阅，主动应用后进入表单。生成按提交字段执行，不再次静默解释覆盖。模型未配置/失败真实提示。

编辑核对expected_revision，成功递增revision并清旧确认。新路线缺证据时保留未知和30分钟规划缓冲，不自动外呼；用户另行授权才查询。

首次确认：摘要/期限/未知确认→同事务Artifact、Trip、版本映射。Trip confirmed是用户确认，verification_status仍可能conditional。

已存行程修改：新草案保留旧快照；确认另核对Trip基线。并发/旧摘要409，失败回滚。列表/详情/恢复只GET，不重复收费。

未连接401；所有权错误404/403；字段/范围422；版本/幂等409。错误保留输入和历史，不伪造成功。
