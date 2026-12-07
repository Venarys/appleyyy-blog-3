# 使用手册（CLI 与 make）

面向站点维护者的操作说明：本地怎么跑、博客怎么写怎么发、服务器怎么部署与巡检。
架构与数据模型见 [README_AI_SUMUP.md](README_AI_SUMUP.md)。

## 1. 本地启动

```bash
uv sync                # 安装依赖（Python 3.12）
uv run webapp demo     # 首次：建库 + 演示数据 + 构建博客
uv run webapp run      # 启动 http://127.0.0.1:8000
```

- 公开博客：<http://127.0.0.1:8000/>
- 私有平台：<http://127.0.0.1:8000/app/login>
- `make preview` 等价于「构建博客 + 启动服务」，改完内容想立刻看效果时用它。

> `demo` / `db seed` 会创建 `demo`、`xiaoyu` 两个演示账号（密码均为 `demo1234`）。已有真实数据时不要执行。

## 2. 写博客与发布

### 新建文章

```bash
make new T="文章标题"
```

- 生成 `content/posts/YYYY-MM-DD-文章标题.md`，自动填好 `title`、`date`、`time`、空标签。
- 设置了 `$EDITOR` 会直接打开编辑器；没设置就手动打开该文件。
- 等价命令：`uv run webapp blog add "文章标题"`。

### frontmatter 格式

```markdown
---
title: "文章标题"
date: 2026-12-07
time: 21:30        # 可省略；不确定时写 XX:XX 占位
tags: [随笔, 技术]
slug: 可选自定义   # 默认取文件名
---

正文……
```

- 归档、标签页、搜索索引都按 `date` + `time` 排序与归类。
- 文章资源（图片、附件等）直接放在 `content/posts/`，在正文里按文件名引用才会被复制进构建产物。
- 旧站文章在 `content/legacy/*.html`，元信息由 `manifest.json` 提供，一般不需要再动。
- 「关于」页就是 `content/about.md`。

### 预览与发布

```bash
make build     # 只本地构建，校验内容/排版（dist/ 全量重建）
make preview   # 本地构建并启动预览
make publish   # 发布文章：同步 content → 服务器构建 → 线上健康检查
```

注意区分：

- **只改了文章内容** → `make publish`。
- **改了代码、模板、CSS/JS、图标** → `make deploy`。`publish` 不会同步这些文件。
- 两者都**不会自动 git commit**，确认无误后自行提交。

`publish` 会用 `rsync --delete` 同步 `content/`，本地删掉的文章线上也会删掉。

## 3. make 命令一览

```bash
make help      # 查看所有命令
```

| 命令 | 作用 |
| --- | --- |
| `make new T="标题"` | 新建 Markdown 草稿并尝试打开编辑器 |
| `make build` | 本地全量构建 `dist/` |
| `make preview` | 本地构建并启动服务预览 |
| `make publish` | 同步 `content/` 到服务器、远程构建、检查线上首页 |
| `make deploy` | 同步代码 → 安装依赖 → 远程构建 → 重启服务 → 健康检查 |
| `make status` | 查看服务、磁盘、证书、最近备份、定时器 |
| `make backup` | 立即触发服务器备份 |
| `make logs` | 查看 webapp 最近 50 行日志 |

可覆盖的变量：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `SERVER` | `yyyserver-ops` | SSH 别名，例如 `make deploy SERVER=myserver` |
| `REMOTE_APP` | `/srv/appleyyy/app` | 服务器上的代码目录 |
| `DOMAIN` | `appleyyy.site` | 线上域名，用于发布后的健康检查 |

服务器侧前置条件：SSH 免密别名、`sudo -n` 权限、systemd 服务 `webapp`、远端 uv 与 `.venv`。

`deploy` 使用 `rsync --delete`，会同步代码并覆盖服务器应用目录；`data/`、`dist/`、`.venv/`、`tools/` 等运行时目录被排除，线上数据库不受影响。

## 4. CLI 命令一览

带参数执行一次性命令；**不带参数**进入交互式控制台（支持 `help`、`exit`/`quit`、方向键历史）。

```bash
uv run webapp                 # 交互式 REPL
uv run webapp --help          # 顶层帮助
uv run webapp <命令> --help   # 子命令参数
```

### 运行与数据

| 命令 | 作用 |
| --- | --- |
| `webapp run [--host] [--port] [--reload]` | 启动 Uvicorn，默认 `127.0.0.1:8000` |
| `webapp demo` | 建库 + 演示数据 + 构建博客 |
| `webapp stats` | 账号、记录、任务、注册点击概览 |
| `webapp export -f csv\|json [-u 用户名\|all]` | 导出学习记录到 `data/export.*` |

### 博客

| 命令 | 作用 |
| --- | --- |
| `webapp blog build` | 全量重建静态博客到 `dist/` |
| `webapp blog add "标题"` | 按当天日期新建 Markdown 草稿 |

### 数据库

| 命令 | 作用 |
| --- | --- |
| `webapp db init` | 建表（幂等） |
| `webapp db seed` | 灌演示账号与数据 |
| `webapp db backup` | 在线备份到 `data/backups/` |
| `webapp db reset` | **危险**：删除数据库并重建，清空全部账号与记录 |

### 账号

| 命令 | 作用 |
| --- | --- |
| `webapp user add 名字 -p 密码 -d 昵称` | 创建账号（`-p` 省略会交互式输入） |
| `webapp user list` | 列出账号 |
| `webapp user passwd 名字` | 改密码，并撤销该账号全部登录令牌 |
| `webapp user disable 名字` | 禁用账号（保留数据） |
| `webapp user revoke-tokens 名字` | 撤销全部登录令牌（全端下线） |
| `webapp unlock` | 清除所有登录失败计数与锁定 |
| `webapp locks` | 查看当前失败计数与锁定状态 |

## 5. 线上维护

```bash
make deploy    # 发布代码（也包含 content，并重新构建）
make publish   # 只发布文章内容
make status    # 服务/磁盘/证书/备份/定时器
make logs      # 最近日志
make backup    # 立即备份数据库
```

线上环境变量由部署脚本注入：`APP_DATA_DIR=/srv/appleyyy/data`、`APP_DIST_DIR`、`APP_CONTENT_DIR` 指向服务器目录；HTTPS 下 `APP_COOKIE_SECURE=1`。

## 6. 常见注意事项

- **缓存**：模板里的 CSS/JS/图标 URL 带文件 mtime 参数，改完静态资源重新部署即可，无需手动清缓存。
- **时区**：全站固定东八区，数据库存本地 ISO 文本；统计按本地日期切分。
- **数据**：本地 `data/app.db` 不是线上数据，线上数据库是唯一事实来源；不要用本地库覆盖服务器。
- **构建产物**：`dist/` 每次全量重建，不要手改。
- **账号安全**：注册不开放，账号用 `webapp user add` 创建；改密码后旧令牌全部失效。
- **验证方式**：项目没有测试套件与 lint，改动后至少跑一次 `webapp blog build`，并实际走一遍登录、记录、博客页面。
