# R1 变更记录

## 正式行程工作流

- RunOut新增saved_trip_id/saved_trip_revision/base_trip_id/base_trip_revision，原字段保留。
- DraftEdit新增activities，严格验证候选/日期/时长；保留标题、攻略、结束时间等现有编辑。
- 新增requirements/preview、routes/refresh、revision及Trip版本查询。
- TripSummary新增revision/source_run_id/verification_status。旧draft仍可读，无来源任务时不展示无效打开按钮。
- 0016迁移保留旧Trip/记忆/到访；正式保存同事务并发检查。
- 聊天/攻略按需展开，核心条件进入首屏；仅规划任务同步恢复URL，保留原故事授权体验。
- 发布检查验证当前副本身份，默认使用R1端口；包内新增共享契约与协作材料。
- CI新增契约/PG业务检查，浏览器工件位置修正；新克隆生成真实test版本身份，已有发行元数据不覆盖。

原R0保持标签冻结；代码和资料在独立R1分支，不合并main、不部署。

## 验收和跨环境修复

- 真实高德冲突/恢复、正式Trip两版与历史保留通过，提交脱敏摘要和业务源码哈希。
- 新克隆CI浏览器/PG18/web通过；Linux旧图像测试缺CJK字体，补CI和容器fonts-noto-cjk依赖，保留测试。
- 本轮不合并、不部署；最终状态由当前提交Actions和发行包验证记录核对。
