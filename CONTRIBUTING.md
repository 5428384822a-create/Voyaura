# 协作开发

R0基线：[r0.1.0-rc.2](https://github.com/5428384822a-create/Voyaura/tree/r0.1.0-rc.2)，3d81dec。R1分支codex/r1-trip-workflow，未验收前不替换main。

```powershell
git clone https://github.com/5428384822a-create/Voyaura.git
cd Voyaura
git switch codex/r1-trip-workflow
git switch -c your-name/your-task
```

从[接续入口](docs/r1/README.md)获取范围、接口、数据、状态、测试和未完成项。需要写权限时由仓库所有者邀请；公开仓库也支持fork后提PR，不共享令牌。

每个PR写用户行为、实现、兼容和验证。业务/API变化同步功能卡、契约、迁移和测试；视觉调整附截图。CI通过仍须核对真实联调。勿上传.local、.env、数据库、私人图片或整个开发目录。真实外部验证用自己的凭证及授权。不得自行合并/部署。
