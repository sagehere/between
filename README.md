# 之间 · Between

![Build multi-arch Docker image](https://github.com/sagehere/between/actions/workflows/docker-publish.yml/badge.svg)

面向成年人的私密探索网站：帮助刚接触 SM 的伴侣或小范围同好了解入门知识、发现共同兴趣、一起制订计划，并温柔地回顾体验。一个账号可创建、加入和切换多个空间；既有双人空间继续保留。

界面采用「暮色山湖」：深紫与夜蓝作底色，暖金色突出重点操作；月光、湖面与远山营造安静、私密的氛围。手机与电脑使用同一域名。

## 界面预览

| 首页（手机） | 偏好卡片 | 悬浮助手 |
| --- | --- | --- |
| ![首页](docs/screenshots/02-home-mobile.png) | ![偏好卡](docs/screenshots/03-preferences-mobile.png) | ![助手](docs/screenshots/08-assistant-mobile.png) |

| 共同发现（分级匹配） | 计划双重确认 | 共同时间线（桌面） |
| --- | --- | --- |
| ![共同发现](docs/screenshots/04-matches-mobile.png) | ![计划](docs/screenshots/05-plan-detail-mobile.png) | ![时间线](docs/screenshots/07-timeline-desktop.png) |

以上为本地真实 Chromium 内核 浏览器走通双人流程时保存的截图（详见「验证状态」）。

## 已实现内容

- **我的资料与隐私**：空间解散和被移除后保留 30 天取回期，主动退出默认转存。账号注销有 15 天冷静期。升级前请阅读[数据保留与恢复](docs/数据保留与恢复.md)，另行保管删除记录。
- **多账号、多空间与成员管理**：任何登录账号都可创建空间并成为所有者；通过一次性、可撤销的邀请链接让新账号或已有账号加入。所有者可改名、设置 2–50 人的人数上限、管理成员、转移所有权或解散空间，成员可退出。每个页面和接口都明确所属空间，跨空间 ID 不能越权访问。
- **多人规则与加入边界**：共同推荐要求当前所有成员都明确作答；计划明确选择至少两名参与者，所有参与者分别确认同一版本，角色可设一人主导其余配合或全体共同策划。加入空间不会看到加入前的共享记录、旧计划或旧指导；退出后访问立即失效。
- 手机顶部点击空间名切换或管理空间，右侧打开助手和消息，底部进入首页和「我的」。
- 「探索 → 偏好与创意」按主题展示相关创意，也可搜索全部创意。自由浏览不改变偏好或共同匹配结果。
- 课程详情和偏好卡下方可发布空间笔记。正文加密保存，成员只能查看本次加入后发布的笔记。仅作者可编辑或删除单条笔记，修改不会改变首次发布时间。
- 现任所有者可在「空间设置 → 重置空间共享内容」勾选共享日记及评论、AI 指导分享、全空间纪念时刻、课程笔记或偏好笔记。确认后撤回所选分享，清空相应评论或所有成员的所选笔记。保留私人原件、指定成员分享、计划和复盘。
- **四类内置中文内容（不依赖 AI）**：32 节循序渐进课程（8 个类别，每类 4 节，其中 17 节安全内容标注参考链接，未经独立临床审核）、100 张偏好主题卡、100 张创意卡、8 套复盘模板。覆盖入门认知、信任与沟通、角色探索、心理与情绪、氛围与仪式感、用品知识、安全教育、结束关怀。
- **偏好卡片**：点选后按「保存偏好」提交，滑动、方向键和跳过均不提交。「全部偏好」可按关键词、分类、已回答、未回答及四档偏好筛选，点开可修改。
- **连续学习**：课程详情可进入上节课、下节课或返回目录，按进入时的分类和分组顺序浏览。切换不会自动改变学习进度。
- **分级匹配**：当前所有成员都明确「感兴趣」才推荐创意；所有人都选择「感兴趣」或「可以了解」且至少一人仍为「可以了解」时，只推荐入门课程和讨论话题；未作答或「暂不考虑」不进入推荐；任一当前成员明确拒绝的主题永不进入共同推荐。共同空间只展示匹配结果，不泄露个人选择或票数；新成员加入后需等其明确作答。
- **多人探索计划与逐人确认**：每份计划明确选择至少两名参与者，角色为一位主导方 + 其余配合方，或全体共同策划，可互换。第一轮每位参与者用各自账号确认同一版后才显示「计划已商定」；开始前所有人再次确认才可开始。参与者、角色、活动、时间、边界、清单任一变化都会使旧确认失效并升级版本；任何参与者都能撤回自己的确认、暂停、恢复或取消。
- **隐私优先的记录**：个人日记默认仅本人可见；可先预览、再分享整篇或**选中的文字**，快照复制到共同时间线，之后改原文不追改快照，作者可撤回。双人复盘独立填写，逐项选择是否分享；未分享的评分不计入任何平均分、时间线或徽章统计。
- **探索地图、时间线、共同里程碑与 9 枚纪念徽章**、偏好变化回顾。
- **AI 助手（全局暖金星光悬浮入口）**：底部对话面板，关闭保留原页面、滚动位置与未提交内容；打开时不发送页面全文、草稿或日记。支持对话、下一步推荐、计划草案、阶段总结。围绕「共同兴趣、计划与边界、已分享复盘、已分享日记、共同里程碑、个人学习进度」按类别预先授权；共同类别需所有相关成员都授权，且在退出空间后失效；每次请求按当前授权即时整理摘要，撤回后下一个请求立即排除；聊天记录不存服务器。AI 不可用时网站核心功能完全正常。AI 接口使用 OpenAI 兼容的 `/chat/completions`，可自定义服务地址、模型、密钥与超时。
- **内容管理后台**：新增、编辑、分类、单条或批量显示、隐藏和删除（含内置）课程、偏好主题、创意、复盘模板；导入/导出内容库（只含教学与创意素材，永远不含个人数据）；可按主题让 AI 批量生成候选稿，管理员预览、修改并确认后才会进入正式库；安全类课程必须人工核验来源才允许发布；AI 辅助内容在页面上清楚标注。内容库内置内容与 AI 建议有明确区分。
- **空间内容库与批量导入**：公共主题/创意由站点管理员维护，空间所有者可在自己的空间隐藏公共项；还可通过 CSV 或 JSON 批量导入本空间的主题、创意，先预览逐行校验，再原子提交，不允许部分导入。列表支持搜索、多选隐藏/显示、归档/恢复和编辑本空间条目。
- **AI 玩法指导**：从具体的偏好主题或玩法生成准备、沟通问题、话术示例、分步骤、停止信号、结束照顾和风险提示；生成前展示将发送给 AI 的目录内容，可选补充不保存，不会使用偏好答案、日记、复盘、计划边界或助手授权摘要。指导按版本加密保存，默认仅自己可见，可整篇分享或撤回；高风险目标不生成操作步骤。AI 不可用时核心功能不受影响。
- **消息推送** 支持 PushPlus 扫码绑定和 Telegram 机器人私聊绑定。两条渠道可同时使用，按空间分别订阅类别和允许显示标题。默认关闭，支持免打扰。空间所有者设定共同记录的展示上限，成员按渠道选择简单提醒、内容摘要或完整正文。仅发送已分享的文字或有权查看的评论，超长内容截断并附链接。
- **空间消息中心** 顶栏铃铛汇总日记分享、评论、回复、计划待确认、计划变更、临近提醒和成员进出。无需绑定外部推送，支持逐条已读和全部已读。
- **隐私与安全基础**：scrypt 密码哈希、登录失败限制与临时锁定、会话 Cookie（HttpOnly / SameSite=Lax / HTTPS 下 Secure）、服务端逐请求权限检查、敏感字段 Fernet 字段级加密、SQLite 一致性快照 + 独立备份密钥加密备份、恢复验证与旧库保留、安全响应头。
- **部署**：一个应用容器（FastAPI 提供 API 与构建好的 Vue 3 + TypeScript 页面），SQLite 在 Docker 命名卷；不发布公网端口，沿用现有 HTTPS 反向代理与共同 Docker 网络。提供 `Dockerfile`、`docker-compose.yml`、`.env.example`、`secrets/README.md` 和中文部署维护文档。

### 更新已有安装

请一起更新前端和后端，并刷新已打开的页面。旧数据库会在首次启动时自动迁移，升级前请先按部署文档备份。自建客户端需同步以下变化。

- 复盘首次保存可不传 `version`，之后保存时须传读取到的 `my_review.updated_at` 作为 `version`。提交复盘时用刚保存的响应构造请求体 `{"version":"保存返回的时间戳"}`。遇到 409 请保留本地回答并重新核对分享选项，不要自动重试。
- 编辑已有日记时，草稿应保留开始编辑时的 `version`。缺少版本或版本冲突的草稿请另存为新日记。

> 多空间版本会**自动升级数据库**：启动时按版本迁移旧结构，旧空间保持原 ID、人数上限 2 和原有数据；升级前请先按部署文档完成加密备份。升级后先不要用旧版应用打开已经迁移的库。现有会话保留，但旧的无空间接口只在账号恰好只有一个空间时兼容；多空间账号必须使用 `/api/spaces/{space_id}/...`，更旧的页面书签会跳转到可用空间。

- 账号与空间分开：`GET /api/auth/me` 返回 `spaces` 列表；空间内业务接口使用 `/api/spaces/{space_id}/...`，由服务端逐请求验证有效成员关系和空间角色。站点管理员 `is_admin` 不拥有任何空间的成员权限。
- 以账号创建空间的接口为 `POST /api/spaces`；所有者为 `POST /api/spaces/{id}/invitations`。邀请链接 `/join/{token}` 对已有账号接受，或供新账号注册后直接加入。人数上限在加入事务中复核，并发接受也不会超员。
- 计划新增 `participant_ids`，角色必须是「一位主导方 + 其余配合方」或「全体共同策划」。`GET /api/plans` 只返回当前用户参与的计划；确认、开始、复盘也只对有效参与者开放。
- 每个账号的偏好、AI 授权和推送选择按空间分开；退出后清除该空间的偏好/AI 授权/推送选择，重新加入不会恢复旧确认或旧历史访问。

- 修改计划时，`PUT /api/plans/{id}` 必须携带读取时的 `version`。版本过期返回 409，请重新读取并核对所有参与者的修改。每份计划最多 30 项活动，超出返回 422。
- 确认日记分享时，将预览返回的 `mode` 和 `text` 原样发到 `POST /api/diary/{id}/share`。整篇内容变化时返回 409，请重新预览。
- AI 草案仅在相关成员授权共同兴趣后加入匹配创意。指定主题时仅选该主题下全体都感兴趣的低强度创意。多主题创意只要关联任一明确拒绝的主题，就从共同推荐和草案活动中排除。AI 生成的自由文本仍需参与者自行核对。

## 技术栈与目录

- 后端：FastAPI（Python 3.12）、SQLite（标准库 `sqlite3`）、`cryptography`（Fernet）、`httpx`（调用 OpenAI 兼容接口与测试）。
- 前端：Vue 3 + TypeScript + Vue Router + Vite；无外部字体、图片或 CDN 依赖（暮色山湖插画为内联 SVG）。
- 前端构建产物由后端根路径同源提供；开发时 Vite 代理 `/api` 到 FastAPI。

```
backend/
  app/
    main.py            FastAPI 工厂、静态文件、安全头
    config.py          env 配置
    crypto.py          Fernet 字段级加密
    db.py              SQLite 结构
    security.py        scrypt、会话、登录失败限制
    seed.py            内置内容装载
    seed_data/         lessons / topics / creatives / review_templates JSON
    matching.py        分级匹配（永远不会返回原始选择或未解锁的创意）
    badges.py          共同徽章（只基于已分享事实）
    services.py        序列化、计划状态、版本变化
    ai.py              OpenAI 兼容客户端、授权摘要、AI 功能
    content_admin.py   内容校验、导入导出、审核
    backup.py          加密备份与恢复 CLI
    cli.py             密钥生成 CLI
    routes/            auth / content / preferences / plans / records / ai_routes / admin / home
  tests/               pytest 测试
  requirements.txt / requirements-dev.txt
frontend/
  e2e/spaces-smoke.mjs 多空间真实浏览器冒烟（playwright-core + 本机 Chrome，可选开发工具）
  src/
    views/             Welcome / Home / Explore / Lesson / Plans / PlanEdit / PlanDetail / Records / Me / Admin
    components/        Icon、DuskScape、BottomNav、AssistantPanel、ToastHost
    api.ts store.ts router.ts utils.ts styles.css
  package.json / pnpm-lock.yaml / pnpm-workspace.yaml / vite.config.ts / tsconfig.json
Dockerfile / docker-compose.yml / .env.example / .dockerignore
.github/workflows/docker-publish.yml  GitHub Actions 多架构镜像构建与 GHCR 发布
docs/部署与维护.md
docs/screenshots/      本地验证截图
secrets/README.md
```

## 本地开发运行

要求：Python 3.12+；Node 24+（或 20+）与 pnpm 10+（也可用 npm 安装前端依赖）。

```bash
# 1）后端依赖（建议在虚拟环境中）
python -m venv .venv && . .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r backend/requirements-dev.txt

# 2）生成数据加密密钥（本地演示用；不要提交 data/）
export PYTHONPATH="$PWD/backend"                    # Windows PowerShell: $env:PYTHONPATH="$PWD\backend"
python -m app.cli generate-key --out data/keys/encryption.key

# 3）构建前端
cd frontend && pnpm install && pnpm build && cd ..

# 4）启动（默认 http://127.0.0.1:8000）
cd backend && uvicorn app.main:create_app --factory --reload --port 8000
```

打开 `http://127.0.0.1:8000`：

1. 首次访问创建第一个账号（站点管理员）和第一个空间；
2. 进入「空间管理」，必要时提高人数上限并生成邀请链接；用另一个浏览器会话 / 隐身窗口打开链接，注册第二个账号或登录已有账号接受；
3. 在「空间管理」提高人数上限并生成邀请链接；新账号打开链接注册并加入，也可用已有账号接受邀请。即可完整体验多人流程。本地 HTTP 下默认不启用 Secure Cookie；部署到 HTTPS 代理时由 compose 设置 `APP_COOKIE_SECURE=1`。

管理员可在「管理后台 → AI 服务」选择服务器环境变量、管理后台或停用。默认读取 `AI_BASE_URL`、`AI_MODEL`、`AI_API_KEY`（可选 `AI_CONTEXT_WINDOW`、`AI_TIMEOUT_SECONDS`、`AI_MAX_TOKENS`）。后台设置加密保存，下一次请求生效。在「管理后台」模式填写接口地址和可选密钥后，点击「拉取模型列表」选择模型，也可手动填写模型 ID。拉取不会保存配置。同一地址可勾选使用已保存的密钥。切换到环境变量或停用会清除后台设置。测试连接使用固定示例，可能产生模型调用费用。

上下文窗口 `AI_CONTEXT_WINDOW` 默认 128000，按实际部署的模型和网关填写。选择接口返回的模型时，若提供窗口信息会自动填入，可手动修正。输入按 UTF-8 字节保守估算并预留 10%，与上游分词结果可能有差异。默认单次请求超时 180 秒。最大输出 `AI_MAX_TOKENS` 为 0 时按任务预算分配，正数为额外硬上限。较小的模型应显式填写实际输出上限。后台统计只覆盖当前服务进程，重启清零，实际 Token 用量取自上游 usage。

对话可选择附带最近六条提问，长问题取首尾节选，超出预算时优先保留最新提问。不会自动重发助手回复。关闭面板会取消附带选项，可在面板内清空对话。

候选稿一次可选 1–5 条。课程、创意、偏好主题、复盘模板每条分别预留 6000、3200、1500、3200 Token。系统按预算拆批，逐批保存到待审核列表，截断、超时、重复或格式异常时最多补试两次。分批和重试可能增加上游费用及整体等待时间。长任务请相应调整反向代理超时，若连接中断请先刷新待审核列表。

在「管理后台 → AI 服务 → AI 助手每日额度」可查看每个账号今日已用次数并单独修改上限。全局默认额度初始为每天 10 次，调整后立即适用于所有跟随默认的账号和新用户。单独保存的额度优先，即使与默认值相同也会保留。点击「恢复默认」即可重新跟随全局设置。设为 0 可停用，修改上限保留当天用量。按 `APP_TIMEZONE`（默认 `Asia/Shanghai`）每日 0 时重置。对话、推荐、阶段总结和计划草案跨空间共用额度。每次调用模型前扣减一次，超时或调用失败也计次，额度用完后返回 HTTP 429。日记、指南及后台模型调用不计入助手额度。

「AI 候选稿」支持逐条删除待审核、已拒绝和已收录的稿件。删除会一并移除该稿件的审核备注，保留正式内容。

首次配置微信收信，请按 [PushPlus 零基础图文教程](docs/PushPlus零基础配置教程.md) 完成管理员设置、成员扫码和首次通知测试。

在「管理后台 → 推送配置」或 `.env` 配置 PushPlus 和 Telegram。后台配置优先。用户在「账号 → 消息推送」绑定并测试，再到「空间设置 → 我的通知」勾选接收范围。回调、密钥和网络要求见[部署与维护第 4.6 节](docs/部署与维护.md)。

内置内容带种子版本号：升级后启动时，若种子版本变化，会自动按当前 `seed_data` 刷新 `is_builtin=1` 的内容（保留管理员的显示、隐藏和删除状态，不改非内置内容）。也可手动检查与重装：

```bash
python -m app.cli content-status     # 查看内置内容版本与前 5 个偏好主题（只读）
python -m app.cli reseed-builtin     # 按当前种子数据刷新内置内容
```

前端单独开发：`cd frontend && pnpm dev`（Vite 运行在 `http://127.0.0.1:5173`，`/api` 代理到 `http://127.0.0.1:8000`，后端需已启动）。

## 测试

```bash
export PYTHONPATH="$PWD/backend"
pytest backend/tests -q -p no:cacheprovider
```

测试会在仓库下 `.testdata/` 创建隔离的临时目录（不访问网络，不使用真实账号或真实密钥）。覆盖：

- 认证、初始化、邀请链接、管理员权限、登录失败锁定与自动解锁；多空间创建/切换、空间角色、人数上限与并发加入、所有权转移、退出后的访问撤销；
- 内置内容数量、唯一性、类别覆盖、主题-课程/创意关联、安全内容来源核验、模板四维评分；
- 两人及三人分级匹配、拒绝/暂不考虑/未作答排除、原始选择不泄露、新成员未作答时不展示旧匹配、偏好历史与加密存储；
- 计划参与者范围、多人角色校验、所有参与者分别确认、不能代替别人确认、参与者/内容修改使确认失效、撤回、暂停/恢复、结束/取消终态、加入前历史不可见；
- 复盘逐项分享、草稿不泄露、未分享评分不进入平均分/计数、不同模板与字段校验、加密存储；
- 日记私有、片段精确匹配、预览、快照不随原文修改、删除原文保留快照、撤回分享、加密存储；
- 共同时间线与徽章只使用已分享内容、里程碑统计；
- 首页按计划状态 / 本人确认 / 个人复盘 / 学习进度 / 共同兴趣动态排序，且不同成员视图不同；
- AI 发送范围（未授权时不携带任何私人数据、共同类别需所有相关成员授权、撤回后下一请求立即排除、学习进度仅本人授权）、超时/上游错误/未配置时的降级、计划草案不自动创建计划、AI 候选稿必须人工审批、安全课程来源强制校验、候选人请求不携带私人数据；
- 管理后台 CRUD、隐藏/发布、导出不包含任何个人数据、导入合并/替换原子性与安全规则；
- 空间内容库的公共/本空间隔离、CSV 批量预览与原子拒绝、引用校验、隐藏/批量操作、不能借导入覆盖公共内容或其他空间；
- AI 玩法指导：只发送选定内容和主动补充、不携带私人记录、提示与正文不落明文、默认私密/分享/撤回、高风险不输出步骤、上游失败不保存；
- 两个渠道的绑定和验证码、订阅默认关闭、空间范围、按渠道控制标题、解绑取消待发通知。
- 从 v1 旧库迁移后登录、偏好、AI 授权、旧邀请、旧计划参与者与确认数据保持可用；
- 加密备份往返：错误备份密钥失败、归档不含 SQLite 明文/密钥、恢复到新路径后新应用实例能用同一数据密钥登录并解密。

前端检查：

```bash
cd frontend
pnpm typecheck      # vue-tsc --noEmit
pnpm build
```

浏览器端到端冒烟（可选；需本机安装 Chrome，并先启动一个使用**全新空数据库**的本地实例）：

```bash
# 例：BASE_URL=http://127.0.0.1:8010，CHROME_PATH 默认指向 Windows 的 Chrome
cd frontend && node e2e/smoke.mjs
```

该脚本用桌面与手机视口真实点击和填写，走通：首次设置 → 提高人数上限 → 邀请链接注册加入 → 双方回答偏好并看到共同匹配 → 第三名成员加入 → 三人共同参与的新计划 → 指导页发送前预览 → 空间内容库权限 → 账号页。`spaces-smoke.mjs` 是新流程的实际实现，旧 `smoke.mjs` 保留为兼容入口。它只作本地验证工具，不属于生产依赖。

## Docker 部署

详见 **[docs/部署与维护.md](docs/部署与维护.md)**。最短流程（VPS 上，仓库根目录）：

```bash
# 仅首次安装。已存在的密钥不可覆盖。以下命令适用于常规 Linux Docker。
(
  set -euC
  umask 077
  mkdir -p secrets
  chmod 700 secrets
  for key in secrets/encryption.key secrets/backup.key; do
    if [ ! -e "$key" ]; then
      value=$(openssl rand -base64 32)
      printf '%s\n' "$value" | tr '+/' '-_' > "$key"
    fi
  done
  sudo chown 10001 secrets/encryption.key secrets/backup.key
  sudo chmod 400 secrets/encryption.key secrets/backup.key
)
if [ ! -e .env ]; then
  (set -euC; umask 077; token=$(openssl rand -hex 32); sed "s/^APP_SETUP_TOKEN=.*/APP_SETUP_TOKEN=$token/" .env.example > .env)
fi
# 从 .env 读取 APP_SETUP_TOKEN，在首次设置页面输入。已有 .env 未设置时用 openssl rand -hex 32 生成后填入。
# 启动前在 .env 填写 PROXY_NETWORK（现有代理实际所在网络名）
docker compose build && docker compose up -d
```

此版包含本地修改，请从源码构建。远端预构建镜像未核实是否包含这些改动。

随后在现有 HTTPS 反向代理把域名指向 `http://couple-app:8080`，不要发布应用端口。备份、独立密钥管理、恢复演练、升级与故障排查见部署文档。

### GitHub 自动构建与预构建镜像

仓库内置 [.github/workflows/docker-publish.yml](.github/workflows/docker-publish.yml)：

- **触发**：推送到 `main`、推送 `v*` 标签或手动 `workflow_dispatch` 时自动构建并发布；Pull Request 只验证构建（不推送镜像）。
- **平台**：一次构建 `linux/amd64`（x86_64）与 `linux/arm64`（ARM64，如 64 位 ARM VPS / 树莓派）的多架构清单。
- **唯一发布目标**：**仅推送到 GitHub Container Registry**（`ghcr.io`），不推送到 Docker Hub 或其他镜像仓库。
- **仓库与镜像**：公开仓库 [github.com/sagehere/between](https://github.com/sagehere/between)，镜像名 `ghcr.io/sagehere/between`。推送到 `main` 会发布 `:latest`、`:main` 与 `:sha-<commit>`；推送 `v*` 标签会发布版本号与 `major.minor` 标签。
- **公开可见性**：公开仓库的 GHCR 包可见性独立于仓库，首次发布后如仍为私有，请在仓库首页右侧 **Packages → 选择容器镜像 → Package settings → Change visibility → Public**。公共包可匿名 `docker pull`；私有包需要 GitHub 账号与 `read:packages` 权限的 PAT 登录 `ghcr.io`。

在 VPS 上使用自动构建的镜像（无需本地编译）：

```bash
# .env 中设置
BETWEEN_IMAGE=ghcr.io/sagehere/between:latest

docker compose pull couple-app
docker compose up -d --no-build
```

仍然需要按部署文档准备 `.env` 中的代理网络名、两个独立密钥 `secrets/encryption.key` 与 `secrets/backup.key`，并接入现有 HTTPS 代理。

## 验证状态（如实区分）

| 验证层级 | 状态 | 说明 |
| --- | --- | --- |
| 本地自动化测试 | ✅ 已执行 | Python 3.12 下 `pytest` 通过，覆盖多空间/并发人数上限、旧库迁移、多人计划、空间内容库、AI 指导与模拟双渠道推送 |
| 前端类型检查 / 构建 | ✅ 已执行 | `vue-tsc --noEmit` 通过；Vite 生产构建成功 |
| 本地浏览器交互检查 | ✅ 已执行 | 无头 Chrome 与 Playwright Core 走通设置首个空间 → 邀请两名成员 → 偏好匹配 → 三人参与计划 → 指导预览 → 空间内容库 → 账号页。`frontend/e2e/spaces-smoke.mjs` 退出码 0；旧入口 `smoke.mjs` 转到该脚本 |
| 模拟 AI 接口 | ✅ 已执行 | 测试中用 `httpx.MockTransport` 模拟 OpenAI 兼容服务：鉴权头、请求格式、授权范围、撤回、超时/错误、计划草案、玩法指导最小发送范围与高风险降级 |
| 模拟双渠道推送 | ✅ 已执行 | 模拟 PushPlus 扫码回调、Telegram 私聊绑定、标题权限和解绑撤回 |
| 真实外部模型服务 | ⚠️ 未执行 | 需要部署者配置服务地址、模型与密钥后，用非私密示例自行验证 |
| 真实渠道送达 | ⚠️ 未执行 | 需在实际部署环境完成扫码、私聊绑定并核对收信 |
| 真实 VPS / Docker 网络 / HTTPS 代理 | ⚠️ 未执行 | 当前交付环境未安装 Docker，也没有可用的真实 VPS 代理；需按部署文档在目标 VPS 验证容器、反向代理网络、域名与恢复演练。本地验证不能替代真实 VPS 验证 |

> 安全课程内容为一般科普并标注了参考来源，不替代医生、心理咨询师或法律专业人员的建议。
