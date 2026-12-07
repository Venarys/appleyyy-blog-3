# AGENTS.md

This file provides guidance to the AI agent when working with code in this repository.

## 仓库范围
- 当前目录 `web_app/src/` 就是 git 仓库根；上层 `cloud_server_config/docs/`、`archive/` 不在本仓库内，不要提交或改动它们。
- 统一用 uv + Python 3.12（`.python-version`），命令走 `uv run webapp ...`，不要用系统 python 或手动 pip。
- `data/`、`dist/`、`.venv/`、`tools/`、`__pycache__/` 是运行时产物，已被 gitignore。不要手改 `dist/`（由构建生成）；不要把本地 `data/app.db` 同步到服务器，线上数据库是唯一事实来源。
- 提交信息用 `fix:` / `feat:` / `chore:` / `docs:` 前缀加中文描述；注释、文档、CLI 输出、页面文案均为中文。

## 常用命令
```bash
uv sync                      # 安装依赖
uv run webapp run            # 启动 http://127.0.0.1:8000
make preview                 # 构建博客并启动
uv run webapp blog build     # 全量重建 dist/（等价 make build）
make new T="标题"            # 新建 Markdown 草稿
make publish                 # 只同步 content/ 到服务器并构建
make deploy                  # 同步代码、装依赖、重启 webapp（需 SSH 别名 yyyserver-ops）
make status / logs / backup  # 服务器巡检
```

- 无测试套件、无 lint 配置。验证方式：`blog build` 成功，并实际启动页面走一遍登录、记录、博客流程。
- 危险命令：`db reset` 清空全部账号与数据；`demo` / `db seed` 会创建 `demo`、`xiaoyu` 账号（密码 `demo1234`）。已有真实数据时先确认再执行。
- `publish` / `deploy` 不会自动提交，代码与内容变更由用户自行 git commit。

## 架构约束（违反会出错）
- FastAPI + SQLAlchemy **Core**（Table / select 表达式，非 ORM）+ 原生 Jinja2 `Environment`（统一走 `app/templating.py::render()`，不用 `Jinja2Templates`）。前端为原生 HTML/CSS/JS，无 Node、无打包、无前端框架，不要引入构建链。
- `app/web.py::create_app()` 路由顺序敏感：先 include `api`、`pages`，再 mount `/static`，最后 mount `/`（StaticFiles 捕获所有未匹配路径）。
- 时间一律用 `config.now()/iso()`（固定东八区，数据库存 ISO 文本）。统计查询用 `substr(created_at, 1, 10/4)` 取本地日期，不要用 SQLite `date()` / `strftime()`，否则 `+08:00` 会被转成 UTC，凌晨记录落到前一天。
- 所有 POST 表单必须带 `csrf_token` 隐藏字段（来自 `auth.tctx()`），对应路由加 `Depends(auth.check_csrf)`。认证 token 数据库只存 sha256；敏感值比较用 `hmac.compare_digest`。
- SQL 只经 `app/db.py` 的 `rows/row/scalar/run` 参数化助手，禁止拼接 SQL 字符串。
- 运行路径必须支持 `APP_DATA_DIR` / `APP_DIST_DIR` / `APP_CONTENT_DIR` 覆盖（`config._p()`），新增数据路径同理。`APP_COOKIE_SECURE` 默认关闭是本地 HTTP 调试所需，线上才设 `1`，不要"顺手修复"。
- 博客构建每次删除 `dist/` 全量重建；`content/posts/` 下的非 `.md` 文件是文章资源，只有文件名出现在该文章渲染后的 HTML 中才会被复制。
- Markdown frontmatter 的 `time` 允许 `XX:XX` 占位；YAML 会把 `20:31` 解析成整数，`bloggen._time_of` 负责还原，不要删掉这段兼容逻辑。
