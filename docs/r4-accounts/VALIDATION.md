# 账号候选实际验收

验收日期：2026-11-30。本轮使用独立库/桶/队列/端口；公开许可西湖摄影及其合成视频，不读取或冒充真实用户旅行。旧R4、加固、原桌面和共享模型进程均保留。

## 已通过

| 检查 | 实际结果 | 证据/命令 |
| --- | --- | --- |
| Python后端全量 | 248通过 | `evidence/api.xml`；api下 `.venv/Scripts/python.exe -m pytest -q` |
| 账号权限专项 | 13通过（含在全量内） | 注册/哈希/Cookie/大小写/CSRF/来源/限流/双账号/过期/设备上限/重置/提交前撤销/记录与媒体对象隔离 |
| PostgreSQL迁移/API/账号 | 132通过 | `evidence/postgres.xml`；`scripts/verify_postgres.py --phase accounts`，专用本地库/独立schema |
| 前端单元 | 111通过 | 在owner兼容模式运行既有测试；新账号组件测试包含失败反馈和不存密码 |
| TypeScript/生产构建 | 通过 | `VITE_AUTH_MODE=accounts npm run build` |
| 旧浏览器完整回归 | 40通过，6专用场景跳过 | `scripts/verify_e2e.py`；账号2/新真实媒体2/旧R3真实媒体2均为需专用环境的场景 |
| 账号真实HTTP浏览器 | 桌面/手机视口2通过 | `evidence/accounts-browser.xml`；注册/保存/刷新/同账号多标签/过期重登保留输入/城市抵达和记忆/双账号隔离/撤销/切换 |
| 真实照片、视频、作品浏览器 | 桌面/手机视口2通过 | `evidence/media-browser.xml`；真实MinIO、Defender、FFmpeg、ComfyUI，生产账户构建 |
| SQLite原生备份恢复 | 通过 | `evidence/sqlite-live.json`：5个对象、1个Provider文件，逐文件/业务摘要、会话失效、独立副本删除 |
| PostgreSQL原生pg_dump/pg_restore | 通过 | `evidence/postgres-live.json`：保留账号和实际媒体、旧会话全部失效、新登录访问、克隆删除不影响源 |
| 私有内容与Range | 通过 | A的照片/缩略图/视频/作品/下载，B均404；撤销/退出后401；视频206、HEAD和哈希已核对 |
| 运维工具 | 本机实际通过 | operator登录读取readiness/operations，短期会话退出；旅客403；monitor写本地无外发 |
| 静态检查/契约/配置 | 通过 | Ruff、`contracts.py --check`、git diff --check；Compose/CI YAML解析 |
| 生产前端依赖 | npm审计通过 | `npm audit --omit=dev --audit-level=high`；开发工具链已有moderate问题沿用加固记录 |

账号和真实媒体共4条新增浏览器场景；与旧40条分开执行和计数，不把跳过场景算通过。测试中的静态地点/文字明确标为软件输入；真实外部服务是存储/扫描/转码/本机图像模型，不声称本次账号专项调用了官方票务/文字模型。

## 本轮发现并修复

1. SQLite naïve时间与UTC比较导致会话回包异常；统一UTC处理，登录/设备专项复验通过。
2. 空闲会话过滤首次漏导入timedelta，设备列表500；修复后全量、账号浏览器通过。
3. 撤销设备的浏览器断言曾先于服务端提交；改为等待实际POST响应及UI完成，再验证另设备401。
4. PostgreSQL限流不应依赖驱动rowcount判断条件upsert；改用SQL RETURNING确认实际落库，132项复验通过。
5. 真实媒体页面测试起初把来源记录展开当作打开媒体；改为点击实际“照片与Vlog”入口，随后验证真实图片解码和视频播放。
6. 实测发现创作页和部分旧城市操作写死AuroraRovella，使新账号403；统一从当前会话获取用户名。增加新账号城市抵达/记忆闭环及真实作品页复验。
7. 运维初轮遇到本机启动尚未完成、生成密码文件换行问题；修正本轮自建文件并等待服务就绪，实际readiness及monitor通过。未改用户已有密码。
8. PG验收包装脚本停机默认60秒曾超时；日志确认随后完成实际停机。将本轮自有测试集群的pg_ctl等待上限改为180秒，重新运行132项PG测试和全新库的真实原生媒体恢复，最终包装脚本退出0且已停机，见 evidence/postgres-cleanup.json；初轮清理失败记录保留。
9. 前端unit曾在accounts环境变量下误运行owner兼容断言；明确测试模式后111通过。账号行为用实际accounts构建/真实HTTP浏览器单独验证。

原始初轮失败日志与数据库留在忽略的.local，不打包外发；Git证据保存实际通过报告及本说明。截图目录 `evidence/screens`；本机完整6张正式空档案截图在源码同级“账号实际截图”。

## 人工可审查的画面

- `screens/login-desktop.png`、`screens/login-mobile.png`：实际登录，无令牌表单，密码未填写。
- `screens/empty-profile-desktop.png`：正式本机空档案，等待行程与最近任务完成读取后截图，保留0统计，不用假旅行填充。
- `screens/actual-media-desktop.png`、`screens/actual-media-mobile.png`：标注公开摄影/合成视频的软件记录，实际读取和播放。
- `screens/actual-work-desktop.png`：实际本机图像模型输出，不是AI概念稿或占位成功图。

所有截图路径以 `evidence` 为基准。已人工查看登录/空档案及媒体/作品布局；手机为浏览器390×844模拟视口，不能称为真机。

## 仍待验证及范围限制

没有iOS/Android实体设备，故相机/照片选择、系统相册、后台切换、真实触摸与弱网硬件仍待验。没有实际发布目标Docker/HTTPS，SecureCookie、可信反向代理/实际IP限流、云端扫描、生产容量/长稳及全量私人数据恢复仍需发布阶段验证。

账号版未新增邮箱/短信找回、注销整个账号、公开发布或多人协作。文本故事为已有记录的本地整理，外部文字模型仍未接入。代码不是安全认证或生产渗透测试结论，已有开发依赖风险未通过强制跨主版本升级掩盖。R5未开发。

本地与CI通过只支持本分支候选交付，不意味着线上已更新。
