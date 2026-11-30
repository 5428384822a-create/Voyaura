# Voyaura · R4独立账号候选版

从已验收的r4.1.0-rc.1独立继续，提供注册登录、设备会话、双账号隔离与逐请求鉴权媒体；保留R4运行加固，暂不进入R5。

- 当前入口：[账号协作手册](docs/r4-accounts/README.md)、[运行/旧owner迁移](docs/r4-accounts/RUNBOOK.md)、[真实验收](docs/r4-accounts/VALIDATION.md)。
- 本机Web http://127.0.0.1:5288/ ，API8090；页面可注册新旅客。维护账户密码仅在本目录.local/operator-password.txt，账号模式不接受旧访问令牌。
- 分支codex/r4-account-sessions；保留加固版目录/标签/5268服务；不合并main、不部署线上。
- 真实文字模型、目标服务器、真机及生产长期运行的边界见验收，不用演练结果冒充真实用户数据。

以下保留历史阶段说明；当前范围以上述账号入口为准。

# Voyaura · R4运行加固

从r4.0.0-rc.1独立继续；本轮提供维护排空、完整关联备份恢复、故障/任务恢复与私有监控工具，保留既有旅行页面和真实链路。

- 团队入口：[docs/r4-hardening/README.md](docs/r4-hardening/README.md)；[运行恢复](docs/r4-hardening/RUNBOOK.md)；[验收](docs/r4-hardening/VALIDATION.md)。
- 分支codex/r4-release-hardening；本机Web http://127.0.0.1:5268/ ，API8080。原R4的5248等服务保留；令牌在本目录.local/access-token.txt。
- 账号功能在加固验收后另分支开发，R5暂不开发。真机/生产发布与长期运行边界见验收记录。

以下保留历史R4及更早阶段说明，当前状态以上述入口为准。

# Voyaura · R4 稳定候选基线

从 R3 标签独立补齐全程分项费用、具体日期开放/门票/预约核对，以及未知图像任务受控结束；继续保留真实规划、正式行程、旅行记录、故事和私有媒体/本地创作。

- 团队入口：[docs/r4/README.md](docs/r4/README.md)；[交接与剩余欠项](docs/r4/HANDOFF.md)；[运行](docs/r4/RUNBOOK.md)；[验收](docs/r4/VALIDATION.md)。
- 分支 `codex/r4-stable-foundation`；起点 `r3.0.0-rc.1 / 6d9df50`。本机 Web http://127.0.0.1:5248/ ，API8070；令牌仅在本目录 `.local/access-token.txt`。
- 保留单 owner，账号登录待决定。人工票务资料不冒充官方实时查询；候选基线不表示已部署线上或已完成多人账户工作包。

以下是历史 R3/R2 与原始项目说明，阶段状态以以上 R4 入口为准。

## 历史：Voyaura · R3 真实媒体与创作

具体旅行记录可上传私有照片/Vlog，经真实安全扫描生成隐私副本；单张确认后调用本地 ComfyUI，保存作品、下载和回到来源记录。任务持久化、未知结果核对与可恢复删除贯穿整个流程。

- 当前协作入口：[docs/r3/README.md](docs/r3/README.md)；[运行复现](docs/r3/RUNBOOK.md)；[接口与状态](docs/r3/DATA_AND_API.md)；[实际验收](docs/r3/VALIDATION.md)。
- R3独立分支 `codex/r3-media-workflow`；基线 `r2.0.0-rc.1 / 33b413b`，保留历史标签和目录。
- 本机入口 http://127.0.0.1:5228/ ；单owner令牌在本目录 `.local/access-token.txt`，不在Git/发行包中。
- 真实模型实测范围为SD1.5单张图生图，不含照片理解、自动到访或模型故事写作；不代表已部署服务器。

以下保留R2文字记录/故事与原始项目说明，R3变更以以上协作入口为准。

## R2 旅行记忆与故事

从已保存旅行出发，主动记录实际经历，逐条选择素材，在本地整理、编辑并确认保存私人故事。旅行计划与实际到访分开；支持同城多次旅行、来源回查及故事历史版本。

- 分支：`codex/r2-trip-memories`；R1基线：`r1.0.0-rc.1` / `a5f21e4`。
- 协作仓库：https://github.com/5428384822a-create/Voyaura 。原Listen167仓库保留为upstream。
- 团队入口：[docs/r2/README.md](docs/r2/README.md)；接口快照：[contracts/openapi.json](contracts/openapi.json)。
- 使用方法：[R2运行手册](docs/r2/RUNBOOK.md)；开发分工和状态：[HANDOFF](docs/r2/HANDOFF.md)。
- R1/R0标签、目录和发行包保留。本分支不合并main，不发布服务器。

## 本轮范围

实际记录包含旅行、稳定地点、发生日期、可选具体时间、来源和版本。新增/编辑/关联/删除均先预览再确认，首次城市点亮另需明确确认。旧城市记忆不自动猜测旅行归属。

故事仅读取逐条选择的1—40条记录；来源版本变化、越权、超限会明确拒绝。正文可编辑，确认后保存独立副本及历史；来源变化撤回未保存草案，已保存副本保持不变并提示来源状态。

R1规划、真实地点/交通授权、活动编辑、正式Trip和历史版本继续保留。预算完整性、日期开放/预约、步行强度等增强事项仍待后续处理。

## 运行与验证

建议Python3.12、Node24 LTS。Windows启动入口`启动_R2.cmd`，默认Web `http://127.0.0.1:5218/`，API `http://127.0.0.1:8050/`。首次需按RUNBOOK安装依赖、构建并初始化专用空数据库；凭证只存本机`.local`，不得提交。

```powershell
cd api
.venv/Scripts/python.exe -m pytest -q
cd ..
npm --prefix web run test
npm --prefix web run build
api/.venv/Scripts/python.exe scripts/contracts.py --check
api/.venv/Scripts/python.exe scripts/verify_e2e.py
```

后端测试在api目录运行。PostgreSQL使用`verify_postgres.py`指向专用localhost测试库，禁止用于生产库。

## 能力边界

本轮故事为本地文字整理，不是外部模型写作或照片理解。单所有者私人档案不等同多人账户系统。默认关闭外部模型/影像调用；测试夹具只在隔离测试库中，生产页面不自动注入演练数据。真实模型、媒体生产栈、影像生成及服务器发布另行验收。

CI、人工截图和实际测试结果见[验证记录](docs/r2/VALIDATION.md)，不能把规划内容当作已完成成果。Codex开发不构成CodeArts真实使用记录。
