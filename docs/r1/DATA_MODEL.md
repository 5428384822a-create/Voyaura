# 数据关系与迁移设计

复用users、agent_runs、agent_artifacts、trips、trip_days、itinerary_stops、transfer_legs和itinerary_evidence。

拟新增TripVersion映射及Trip当前来源/版本字段。每个已确认版本对应不可变AgentRun和SavedArtifact；Trip为最新确认日程的关系型投影。保留真实来源/坐标/日期/交通和未知语义。

修订草案的Trip基线由服务端写入request_snapshot，RunCreate不接受任意指定他人的Trip。确认核对所有权和版本，原子更新。创建草案不改变Trip/到访。

迁移兼容SQLite/PostgreSQL，保留旧Trip/Artifact，不在GET自动转换。仅迁移独立R1档案。实际字段和迁移编号实现后更新，设计不算已实现。
