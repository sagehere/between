# 之间 · Between

![Build multi-arch Docker image](https://github.com/sagehere/between/actions/workflows/docker-publish.yml/badge.svg)

仅供夫妻二人使用的私密网站：帮助刚接触 SM 的成年伴侣了解入门知识、发现共同兴趣、一起制订计划，并温柔地回顾体验。

界面采用「暮色山湖」：深紫与夜蓝作底色，暖金色突出重点操作；月光、湖面与远山营造安静、私密的氛围。手机与电脑使用同一域名。

## 界面预览

| 首页（手机） | 滑动式偏好问卷 | 悬浮助手 |
| --- | --- | --- |
| ![首页](docs/screenshots/02-home-mobile.png) | ![偏好卡](docs/screenshots/03-preferences-mobile.png) | ![助手](docs/screenshots/08-assistant-mobile.png) |

| 共同发现（分级匹配） | 计划双重确认 | 共同时间线（桌面） |
| --- | --- | --- |
| ![共同发现](docs/screenshots/04-matches-mobile.png) | ![计划](docs/screenshots/05-plan-detail-mobile.png) | ![时间线](docs/screenshots/07-timeline-desktop.png) |

以上为本地真实 Chromium 内核 浏览器走通双人流程时保存的截图（详见「验证状态」）。

## 已实现内容

- **两个独立账号 + 一个共同空间**：首位创建者通过一次性的邀请码邀请伴侣；双方各自登录、各自填写偏好、各自写日记、各自复盘。任何一方都不能替另一方确认。
- **四类内置中文内容（不依赖 AI）**：32 节循序渐进课程（8 个类别，每类 4 节，其中 17 节安全内容标注参考链接，未经独立临床审核）、100 张偏好主题卡、100 张创意卡、8 套复盘模板。覆盖入门认知、信任与沟通、角色探索、心理与情绪、氛围与仪式感、用品知识、安全教育、结束关怀。
- **滑动式偏好问卷**：每次一张主题卡，右滑感兴趣、上滑可以了解、左滑暂不考虑、下滑跳过，明确拒绝使用独立按钮；可回看修改，记录自己的偏好变化。
- **分级匹配**：双方都「感兴趣」才推荐创意；双方「可以了解」或一方可以了解、一方感兴趣时，只推荐入门课程和讨论话题；未作答或「暂不考虑」不进入推荐；任一方明确拒绝的主题永不进入共同推荐。共同空间只展示匹配结果，不泄露任何一方的单项选择。
- **探索计划与双重确认**：每份计划单独选择角色（主导方 / 配合方 / 共同策划，可互换）。第一轮双方各自确认同一版计划后才显示「计划已商定」；开始前双方再次确认才显示「双方当前愿意开始」。角色、活动、时间、边界、清单任一变化都会使旧确认失效并升级版本；任何一方都能随时撤回自己的确认、暂停、恢复或取消。
- **隐私优先的记录**：个人日记默认仅本人可见；可先预览、再分享整篇或**选中的文字**，快照复制到共同时间线，之后改原文不追改快照，作者可撤回。双人复盘独立填写，逐项选择是否分享；未分享的评分不计入任何平均分、时间线或徽章统计。
- **探索地图、时间线、共同里程碑与 9 枚纪念徽章**、偏好变化回顾。
- **AI 助手（全局暖金星光悬浮入口）**：底部对话面板，关闭保留原页面、滚动位置与未提交内容；打开时不发送页面全文、草稿或日记。支持对话、下一步推荐、计划草案、阶段总结。围绕「共同兴趣、计划与边界、已分享复盘、已分享日记、共同里程碑、个人学习进度」按类别预先授权；共同类别需双方都授权；每次请求按当前授权即时整理摘要，撤回后下一个请求立即排除；聊天记录不存服务器。AI 不可用时网站核心功能完全正常。AI 接口使用 OpenAI 兼容的 `/chat/completions`，可自定义服务地址、模型、密钥与超时。
- **内容管理后台**：新增、编辑、分类、隐藏/显示、删除（非内置）课程、偏好主题、创意、复盘模板；导入/导出内容库（只含教学与创意素材，永远不含个人数据）；可按主题让 AI 批量生成候选稿，管理员预览、修改并确认后才会进入正式库；安全类课程必须人工核验来源才允许发布；AI 辅助内容在页面上清楚标注。内容库内置内容与 AI 建议有明确区分。
- **隐私与安全基础**：scrypt 密码哈希、登录失败限制与临时锁定、会话 Cookie（HttpOnly / SameSite=Lax / HTTPS 下 Secure）、服务端逐请求权限检查、敏感字段 Fernet 字段级加密、SQLite 一致性快照 + 独立备份密钥加密备份、恢复验证与旧库保留、安全响应头。
- **部署**：一个应用容器（FastAPI 提供 API 与构建好的 Vue 3 + TypeScript 页面），SQLite 在 Docker 命名卷；不发布公网端口，沿用现有 HTTPS 反向代理与共同 Docker 网络。提供 `Dockerfile`、`docker-compose.yml`、`.env.example`、`secrets/README.md` 和中文部署维护文档。

### 更新已有安装

请一起更新前端和后端，刷新已打开的页面。无需迁移数据库。自建客户端需同步以下变化。

- 修改计划时，`PUT /api/plans/{id}` 必须携带读取时的 `version`。版本过期返回 409，请重新读取并核对双方的修改。每份计划最多 30 项活动，超出返回 422。
- 确认日记分享时，将预览返回的 `mode` 和 `text` 原样发到 `POST /api/diary/{id}/share`。整篇内容变化时返回 409，请重新预览。
- AI 草案仅在双方授权共同兴趣后加入匹配创意。指定主题时仅选该主题下双方都感兴趣的低强度创意。多主题创意只要关联任一明确拒绝的主题，就从共同推荐和草案活动中排除。AI 生成的自由文本仍需双方自行核对。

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
  e2e/smoke.mjs       真实浏览器端到端冒烟（playwright-core + 本机 Chrome，可选开发工具）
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

1. 首次访问创建第一个账号（管理员），复制显示的邀请码；
2. 用另一个浏览器会话 / 隐身窗口打开同一地址，选择「使用邀请码加入」创建第二个账号；
3. 即可完整体验两人流程。本地 HTTP 下默认不启用 Secure Cookie；部署到 HTTPS 代理时由 compose 设置 `APP_COOKIE_SECURE=1`。

如需本地开启 AI：在启动后端前设置 `AI_BASE_URL`、`AI_MODEL`、`AI_API_KEY`（可选 `AI_TIMEOUT_SECONDS`、`AI_MAX_TOKENS`）。不设置时助手会提示未配置，其他功能不受影响。

内置内容带种子版本号：升级后启动时，若种子版本变化，会自动按当前 `seed_data` 刷新 `is_builtin=1` 的内容（保留管理员「隐藏/显示」的选择，不改非内置内容）。也可手动检查与重装：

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

- 认证、初始化、邀请码、第三人加入被拒、管理员权限、登录失败锁定与自动解锁；
- 内置内容数量、唯一性、类别覆盖、主题-课程/创意关联、安全内容来源核验、模板四维评分；
- 分级匹配的全部组合、拒绝/暂不考虑/未作答排除、原始选择不泄露、偏好历史与加密存储；
- 计划角色校验、两轮确认、不能代替对方确认、任何修改使两轮确认失效并标记分工变化、撤回、暂停/恢复清除二轮确认、结束/取消终态；
- 复盘逐项分享、草稿不泄露、未分享评分不进入平均分/计数、不同模板与字段校验、加密存储；
- 日记私有、片段精确匹配、预览、快照不随原文修改、删除原文保留快照、撤回分享、加密存储；
- 共同时间线与徽章只使用已分享内容、里程碑统计；
- 首页按计划状态 / 本人确认 / 个人复盘 / 学习进度 / 共同兴趣动态排序，且两人视图不同；
- AI 发送范围（未授权时不携带任何私人数据、共同类别需双方授权、撤回后下一请求立即排除、学习进度仅本人授权）、超时/上游错误/未配置时的降级、计划草案不自动创建计划、AI 候选稿必须人工审批、安全课程来源强制校验、候选人请求不携带私人数据；
- 管理后台 CRUD、隐藏/发布、导出不包含任何个人数据、导入合并/替换原子性与安全规则；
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

该脚本用 390×844 手机视口和 1440×900 桌面视口真实点击、拖动、填写、上传预览与截图，走通：首次设置 → 邀请码加入 → 偏好卡点按与滑动 → 创意级匹配 → 创建计划 → 两轮确认 → 开始/结束 → 复盘逐项分享 → 日记选中片段预览并分享 → 源文修改不影响快照 → 时间线/徽章 → 助手开关与 AI 不可用提示 → 授权开关 → 后台 → 课程完成。它只作本地验证工具，不属于生产依赖。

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
| 本地自动化测试 | ✅ 已执行 | Python 3.12 下 `pytest` 共 35 项全部通过，覆盖 SQLite、Fernet 加密、内置内容种子刷新及 FastAPI 路由 |
| 前端类型检查 / 构建 | ✅ 已执行 | `vue-tsc --noEmit` 通过；Vite 生产构建成功 |
| 本地浏览器交互检查 | ✅ 已执行 | 无头 Chrome 与 Playwright Core 走通双账号关键路径，含计划改版、双重确认、日记片段与整篇分享。`frontend/e2e/smoke.mjs` 退出码 0。历史截图见 [docs/screenshots](docs/screenshots) |
| 模拟 AI 接口 | ✅ 已执行 | 测试中用 `httpx.MockTransport` 模拟 OpenAI 兼容服务：鉴权头、请求格式、授权范围、撤回、超时/错误、计划草案、候选稿审核 |
| 真实外部模型服务 | ⚠️ 未执行 | 需要部署者配置服务地址、模型与密钥后，用非私密示例自行验证 |
| 真实 VPS / Docker 网络 / HTTPS 代理 | ⚠️ 未执行 | 当前交付环境未安装 Docker，也没有可用的真实 VPS 代理；需按部署文档在目标 VPS 验证容器、反向代理网络、域名与恢复演练。本地验证不能替代真实 VPS 验证 |

> 安全课程内容为一般科普并标注了参考来源，不替代医生、心理咨询师或法律专业人员的建议。
