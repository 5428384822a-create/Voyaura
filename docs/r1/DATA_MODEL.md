# R1 数据关系与迁移

迁移0016_trip_workflow接在0015合并头之后，支持SQLite/PostgreSQL。旧Trip数据保留，新增revision默认1、source_run_id为空、verification_status为unverified；不自动转换历史Artifact、不清空到访或记忆。

- AgentRun：一次规划或修订草案，expected_revision用于乐观并发；confirmed后保留不可变来源。
- SavedArtifact：一份已确认内容快照，run_id唯一。
- Trip：复用现有正式行程，新增revision、source_run_id、verification_status。当前days/stops/legs/evidence为最新已确认版本的关系型投影。
- TripVersion：trip_id+revision唯一，run_id唯一，关联Artifact；保留每次确认的任务与产物。

首次确认在同一事务CAS锁定AgentRun、保存Artifact、创建Trip及版本映射。重复确认返回同一标识。

从confirmed计划POST revision，服务端写入trip_context基线；创建草案不更新Trip。新确认CAS核对Trip所有权和基线版本后替换当前投影，历史Run/Artifact不改。两个并发草案只有符合当前基线的能提交，失败事务回滚，草案保留。

当前投影的ItineraryStop UUID可能在版本更新时变化；历史定位使用版本/run与candidate_id。尚未建立实际Visit/Event的跨版本关联，不把本轮投影ID当成永久到访标识。

confirmed是用户保存状态，conditional是内容核实状态，两者不能混用。POI verified仅指来源地点；日期开放/完整费用依然单独核实。空费用保留null，新路段缺证据保留unknown；30分钟仅是规划缓冲。

降级迁移会去掉R1版本映射/字段，不会恢复旧投影；回退前应备份R1库。源代码回退不能替代数据恢复。原桌面和R0库本轮未迁移。
