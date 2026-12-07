# README_AI_SUMUP

面向开发者与 AI 的技术/功能摘要，按当前代码现状整理。面向普通访客的介绍见 [README.md](README.md)。

## 1. 项目定位

一个尽量轻量的 Python 全栈个人站点，包含两部分：

- **公开静态博客**：由自研生成器把 Markdown / 旧文 HTML 构建成 `dist/` 纯静态页面。
- **私有学习平台**：登录后使用的学习记录、热力图、趋势图、任务甘特图、随手记与导出。

设计目标是「单机可跑、依赖少、无 Node 构建链」，适合个人或很小的熟人圈子，不追求多租户隔离。

## 2. 技术栈

| 层 | 选型 | 说明 |
| --- | --- | --- |
| 运行时 | Python 3.12 + uv | `.python-version`、`pyproject.toml`、`uv.lock` 统一为 3.12 |
| Web 框架 | FastAPI | 页面路由 + JSON API，关闭自带 `/docs` |
| 模板 | Jinja2（原生 Environment） | 不用 `Jinja2Templates`，统一走 `app/templating.py::render()` |
| 数据库 | SQLite + SQLAlchemy Core | 不使用 ORM，表用 `Table` 定义，查询用 `select()` 表达式 |
| 认证 | argon2-cffi（缺失时降级 scrypt） | 密码哈希；会话 token 只存 sha256 |
| 博客生成 | Markdown + Pygments + PyYAML | 自研生成器，零 Node |
| 图表 | ECharts（本地 vendor） | 热力图、趋势图，移动端自适应 |
| 公式 | MathJax（本地 vendor） | 仅文章含公式时加载，SVG 输出 |
| 前端 | 原生 HTML/CSS/JS | 无框架、无打包，主题切换与代码复制为手写脚本 |
| CLI | Typer | 支持一次性命令与无参数交互式 REPL |

主要依赖（见 `requirements.txt` / `pyproject.toml`）：FastAPI、Uvicorn、Jinja2、SQLAlchemy、python-multipart、Markdown、Pygments、PyYAML、Typer、argon2-cffi。

## 3. 目录结构

```
src/
├── pyproject.toml          项目元数据与 webapp 入口
├── requirements.txt        运行依赖（与 pyproject 对齐）
├── uv.lock                 锁定依赖
├── LICENSE                 MIT
├── app/
│   ├── config.py           路径、时区、业务常量
│   ├── db.py               SQLite 引擎与 rows/row/scalar/run 助手
│   ├── models.py           SQLAlchemy Core 表定义
│   ├── auth.py             密码、token、登录锁定、验证码、CSRF
│   ├── web.py              全部页面路由与 JSON API
│   ├── services.py         统计聚合与甘特图数据
│   ├── bloggen.py          静态博客生成器
│   ├── templating.py       Jinja2 环境、静态资源版本号与安全的 Markdown 渲染
│   ├── cli.py              命令行控制台
│   ├── templates/          博客与平台页面模板
│   └── static/             CSS、前端 JS、ECharts、MathJax、图标
└── content/
    ├── posts/*.md          新写的 Markdown 文章
    ├── legacy/*.html       旧博客导入的正文 + manifest.json
    └── about.md            关于页
```

运行时产物 `data/`、`dist/`、`.venv/`、`tools/`、`__pycache__/` 均被 `.gitignore` 忽略。

## 4. 本地运行与构建

```bash
# 按 uv.lock 安装依赖（Python 3.12）
uv sync

# 首次：建库 + 演示数据 + 生成博客
uv run webapp demo

# 启动，默认 http://127.0.0.1:8000
uv run webapp run

# 全量重建静态博客到 dist/
uv run webapp blog build

# 不带参数进入交互式控制台
uv run webapp
```

等价的直接调用方式：

```bash
.venv/bin/python -m app.cli run
.venv/bin/python -m app.cli blog build
```

> 空仓库第一次启动时，若 `dist/index.html` 不存在，`app/web.py` 在导入阶段会自动执行一次 `bloggen.build()`。

## 5. 架构与请求流

```
浏览器
  ├── /                → StaticFiles(dist/)        静态博客（兜底捕获所有未匹配路径）
  ├── /static/**       → StaticFiles(app/static/)  CSS / JS / 图片 / vendor
  ├── /app/**          → pages 路由                HTML 页面（登录后）
  └── /app/api/**      → api 路由                  JSON 数据
```

- 路由注册顺序固定：先 `api`，再 `pages`，最后 `/static` 与 `/`；`/` 必须最后 mount，否则会吞掉其他路径。
- 页面与 API 都集中在 `app/web.py`，这是为降低 v0.x 复杂度的刻意选择。
- 数据库访问统一走 `app/db.py` 的参数化助手，不拼接 SQL 字符串。
- 模板里的 CSS/JS/图标 URL 通过 `templating.asset_ver()` 追加文件 mtime 查询参数，文件一变 URL 就变，避免浏览器继续用旧缓存。
- 所有时间通过 `config.now()/iso()` 生成，固定东八区（UTC+8），数据库中以 ISO 文本存储。
- 依赖注入用于认证：页面用 `auth.require_user`，API 用 `auth.require_api_user`，所有 POST 额外依赖 `auth.check_csrf`。

## 6. 数据模型

| 表 | 关键字段 | 用途 |
| --- | --- | --- |
| `users` | username(unique)、password_hash、display_name、bio、is_active | 账号与个人资料 |
| `auth_tokens` | user_id、token_hash(unique)、kind(session/remember)、expires_at、revoked | 登录令牌，只存 sha256 |
| `login_attempts` | scope_key(unique)、failures、first_failed_at、locked_until | IP / 用户名维度的失败计数与锁定 |
| `tasks` | user_id、title、status(todo/doing/done)、planned_start、planned_end、completed_at | 任务与甘特图 |
| `study_records` | user_id、completed/ongoing 任务 id 与文本快照、duration_h、detail、insights、mood、importance(1-5) | 学习记录 |
| `notes` | user_id、title、body、created_at、updated_at | 随手记 |
| `register_clicks` | cnt、updated_at | 注册页访问计数（单行种子数据） |

约定：

- `study_records` 同时保存任务 id 与标题快照；任务改名或删除后，历史记录仍显示当时的标题。
- `tasks.planned_end` 保留字段，但甘特图不使用它：进行中任务画到今天，已完成任务画到完成日。
- SQLite 开启 WAL、`busy_timeout=5000`、`foreign_keys=ON`。

## 7. 认证与安全

- **密码**：优先 argon2；`argon2-cffi` 不可用时自动降级到标准库 scrypt（n=2^14, r=8, p=1）。
- **会话**：`sid` 默认 7 天，勾选「记住我」额外发放 `rid` 180 天；数据库只存 token 的 sha256，比较用 `hmac.compare_digest`。
- **防爆破**：按客户端 IP 与用户名双维度计数；15 分钟窗口内失败 5 次进入锁定，锁定时长按 15 分钟 → 1 小时 → 24 小时递增。
- **验证码**：同一维度失败 3 次后，登录表单出现纯文本算术题，答案与一次性 `cap_id` 绑定，5 分钟有效。
- **防枚举**：账号不存在与密码错误统一返回「用户名或密码错误」。
- **CSRF**：所有 POST 表单带隐藏字段 `csrf_token`，值由 `sid` 派生，路由用 `Depends(auth.check_csrf)` 校验；Cookie 为 `SameSite=Lax`。
- **XSS**：随手记正文先 HTML 转义再渲染 Markdown，并过滤 `javascript:` 等链接协议；模板默认自动转义。
- **Cookie**：`secure` 由环境变量 `APP_COOKIE_SECURE` 控制，默认关闭以支持本地 HTTP 调试；线上 HTTPS 部署设置 `APP_COOKIE_SECURE=1`。

## 8. 博客子系统

### 内容格式

`content/posts/*.md` 使用 YAML frontmatter：

```markdown
---
title: "文章标题"
date: 2026-11-24
time: 22:54        # 可省略或用 XX:XX 占位
tags: [深度学习, 读书笔记]
slug: 可选自定义
---
```

- `slug` 默认取文件名，文章 URL 为 `/posts/<slug>/`。
- `time` 未填或写 `XX:XX` 时按 00:00 排序；YAML 把 `20:31` 解析成整数时会自动还原。
- 摘要取正文去标签后的前 140 个字符。
- `content/posts/` 下的非 Markdown 文件视为文章资源（图片、附件、Jupyter `*_files/`），只有被正文按文件名引用时才复制到该文章的 `dist` 目录。

旧文放在 `content/legacy/*.html`，由 `manifest.json` 提供标题、日期、标签、是否含公式等元信息；新文与旧文合并后按日期、时间倒序排列。

### 构建产物（`dist/`）

每次 `blog build` 会先删除 `dist/` 再全量重建：

- `index.html` 首页文章列表
- `archive/index.html` 按月份归档
- `tags/index.html` 与 `tags/<tag>/index.html` 标签页
- `posts/<slug>/index.html` 文章详情
- `about/index.html` 关于页
- `search.html` 搜索页
- `search-index.json` 构建时生成的搜索索引（标题、日期、时间、标签、URL、摘要）

### 前端能力

- 浅色/深色主题切换，状态存 `localStorage`，`<head>` 内尽早执行避免闪烁。
- 移动端（≤900px）侧栏头像卡片保留：头像居左，右侧为站名、简介、文章/标签数与 GitHub/Bilibili/知乎单色图标；主题切换收成图标并右对齐到导航行末尾。
- 「关于」页展示邮箱图标 + 纯文本邮箱（刻意不做 `mailto:` 跳转）。
- 文章含公式时才加载本地 MathJax，输出 SVG，跳过 `pre/code`。
- 代码块用 Pygments 高亮，带行号与复制按钮。
- 搜索为纯前端过滤：加载 `search-index.json` 后按标题、标签、摘要做子串匹配。
- 全站无前端框架、无打包步骤。

## 9. 私有学习平台

入口 `/app/login`。目前**不开放自助注册**，账号由管理员用 CLI 创建；`/app/register` 只展示「不开放注册」说明并累加访问计数。

| 模块 | 路径 | 功能 |
| --- | --- | --- |
| 概览 | `/app/` | 今日时长、累计时长、记录条数；年度热力图（窄屏横向滚动）；近 30 天趋势（移动端显示最近 14 天）；可切换年份与查看用户 |
| 提交记录 | `/app/records/new` | 选择已完成/进行中任务或自定义文本，填写时长、详情、心得、心情、重要度 |
| 学习记录 | `/app/records` | 分页（每页 20 条）、按用户筛选、查看/编辑/删除 |
| 任务甘特图 | `/app/tasks` | 任务增删改；自定义 DOM 甘特图，不用 ECharts |
| 随手记 | `/app/notes` | 所有登录用户可读；仅作者可编辑/删除；正文按 Markdown 渲染 |
| 个人信息 | `/app/me` | 修改昵称与简介 |
| 导出 | `/app/export` | 导出 CSV / JSON 学习记录 |

### 任务与甘特图

- 状态：`todo` / `doing` / `done`。
- 进行中任务从 `planned_start` 画到「今天」，每天自动延长。
- 已完成任务从 `planned_start` 画到 `completed_at`；再次编辑完成状态不会改掉原完成日。
- 计划中任务只占开始日；没有计划开始日的任务用创建日期兜底。
- 甘特图是原生 DOM/CSS 实现，表头按自然月与日号渲染，支持横向滚动与「今天」竖线。

### JSON API

| 方法 | 路径 | 返回 |
| --- | --- | --- |
| GET | `/app/api/records/today` | 今日学习时长 |
| GET | `/app/api/stats/summary` | 今日/累计时长、记录数 |
| GET | `/app/api/stats/heatmap` | 指定年份的每日时长 |
| GET | `/app/api/stats/trend` | 近 30 天每日时长 |
| GET | `/app/api/tasks/gantt` | 甘特图任务起点、状态、完成日 |

## 10. 统计口径

- 所有「今天」「昨天」「某年」都按东八区墙上时间计算。
- `created_at` 存的是本地 ISO 文本；热力图/趋势用 `substr(created_at, 1, 10)` 取日期，避免 SQLite 把 `+08:00` 转成 UTC 后把凌晨记录算到前一天。
- 热力图按年返回 `[日期, 小时]`；趋势固定返回最近 30 天（含今天）的连续日期序列，缺失日期补 0。移动端前端只截取最后 14 天展示，接口本身不变。

## 11. CLI

不带参数运行进入交互式 REPL（支持 `help`、`exit`/`quit`、上下方向键历史、带引号参数）；带参数执行一次性命令。

| 命令 | 作用 |
| --- | --- |
| `run [--host] [--port] [--reload]` | 启动 Uvicorn，默认 127.0.0.1:8000 |
| `demo` | 建库 + 演示数据 + 构建博客（会创建 demo 账号，已有真实数据时慎用） |
| `blog build` | 全量重建静态博客 |
| `blog add "标题"` | 按日期新建 Markdown 草稿 |
| `db init` | 建表（幂等） |
| `db seed` | 灌演示数据 |
| `db reset` | 删除数据库并重建（危险） |
| `db backup` | 备份数据库到 `data/backups/` |
| `user add <名字> -p <密码> -d <昵称>` | 创建账号 |
| `user list` | 列出账号 |
| `user passwd <名字>` | 改密码并撤销该账号全部令牌 |
| `user disable <名字>` | 禁用账号（保留数据） |
| `user revoke-tokens <名字>` | 撤销该账号全部登录令牌 |
| `unlock` / `locks` | 解除/查看登录锁定 |
| `export -f csv\|json [-u 名字\|all]` | 导出学习记录 |
| `stats` | 账号、记录、任务、访问计数概览 |

## 12. 配置与环境变量

路径均可在环境变量中覆盖，业务代码无需修改：

| 变量 | 默认值 | 含义 |
| --- | --- | --- |
| `APP_DATA_DIR` | `src/data` | 数据库、备份等运行数据 |
| `APP_DIST_DIR` | `src/dist` | 博客构建输出 |
| `APP_CONTENT_DIR` | `src/content` | Markdown 与旧文内容 |
| `APP_COOKIE_SECURE` | `0` | 登录 Cookie 的 `secure` 标记，线上 HTTPS 设为 `1` |

其他常量集中在 `app/config.py`：会话 7 天、记住我 180 天、15 分钟窗口内 5 次失败锁定、3 次失败触发验证码、锁定时长阶梯等。

## 13. 设计取舍与已知边界

- **刻意不用 ORM**：SQLAlchemy Core 足够表达查询，少一层抽象；代价是复杂关联要手写 join。
- **刻意不用前端框架**：页面交互简单，原生 JS 体积小、无构建链；代价是组件复用靠模板与手写函数。
- **单文件路由**：`web.py` 同时放页面与 API，便于 v0.x 快速迭代，后续可拆 `routers/`。
- **SQLite 单机**：适合个人单节点；高并发写入或多实例部署需要换数据库。
- **多用户但非多租户**：登录用户之间可以互相查看学习统计与记录（个人信息仅本人可改）。若面向陌生人开放，需要补访问控制。
- **不开放注册**：账号只能由 CLI 创建，避免公开站点被随意注册。
- **无测试与 lint 配置**：当前验证方式为实际启动页面检查；改动后建议至少跑一次 `blog build` 和登录流程。
- **第三方静态资源**：ECharts、MathJax 以文件形式放在 `app/static/`，不走 npm/CDN；升级需手动替换文件。

## 14. 协议与第三方

- 本项目代码采用 [MIT License](LICENSE)，Copyright (c) 2026 yyy。
- 第三方依赖与 vendor 文件遵循各自协议，例如 ECharts、MathJax 为 Apache-2.0，Pygments 为 BSD；MIT 不改变这些组件的授权。
