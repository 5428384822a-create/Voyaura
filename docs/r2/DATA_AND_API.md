# R2 数据与接口边界

- Trip是旅行容器，保存计划不证明实际到访。
- 复用CityMemory作为实际记录。新增可空trip_id/place_id、occurred_on、time_precision、record_timezone、revision；旧记录保留legacy_datetime。
- MemoryPlace为用户范围内的稳定地点快照。高德POI以provider+POI+城市识别；手工站点使用旅行+名称+坐标等完整指纹，不按重名合并。记录保留来源行程版本，不依赖会被重建的ItineraryStop外键。
- CityVisit仍为城市聚合；创建首条记录时须明确确认城市点亮。删除单条记录不撤销用户独立确认的城市到访。
- 日期精度记录的occurred_at仅是兼容查询锚点，不能当作精确到访时刻；用户输入是user_recorded，非GPS证明。不接受未来实际记录。
- 旧城市记录关联到旅行须预览、明确确认及乐观版本检查，不按城市/日期自动关联。
- 故事在AgentRun中整理/编辑，确认后SavedArtifact为不可变副本；TripStory与StoryVersion保存当前投影和历史。来源变化撤回未保存草案，已保存副本保留并显示来源当前状态。
- 本轮本地整理，不向模型传私人材料。显式选择最多40条，总正文超过限额直接报错，不截断。

接口目标：旅行下记录列表/详情；创建/编辑/关联/删除预览与确认；旅行下故事列表/来源选择/修订/历史；复用Agent草案编辑和确认。精确字段以同分支contracts/openapi.json为准，测试通过前不标已交付。
