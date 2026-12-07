# 博客与部署常用操作。用法：make help
SERVER       ?= yyyserver-ops
REMOTE_APP   ?= /srv/appleyyy/app
DOMAIN       ?= appleyyy.site
REMOTE_ENV   := HOME=/srv/appleyyy APP_DATA_DIR=/srv/appleyyy/data APP_DIST_DIR=$(REMOTE_APP)/dist APP_CONTENT_DIR=$(REMOTE_APP)/content
RSYNC        := rsync -a --rsync-path="sudo -n rsync"
SYNC_EXCLUDES := --exclude '.git' --exclude '.venv' --exclude 'data' --exclude 'dist' \
                 --exclude 'tools' --exclude '__pycache__' --exclude '*.pyc' \
                 --exclude 'yyy_ideas' --exclude '.codebuddy'

.PHONY: help new preview build publish deploy status backup logs

help:
	@echo 'make new T="标题"   新建文章并打开 $$EDITOR'
	@echo 'make preview          本地构建并启动预览'
	@echo 'make build            仅本地构建（校验内容）'
	@echo 'make publish          发布文章：同步 content → 服务器构建 → 健康检查'
	@echo 'make deploy           发布代码：全量同步 → 依赖 → 重启 → 健康检查'
	@echo 'make status           查看服务/证书/备份状态'
	@echo 'make backup           立即执行服务器备份'
	@echo 'make logs             查看 webapp 最近日志'

new:
	@test -n "$(T)" || { echo '用法: make new T="标题"'; exit 1; }
	@out=$$(uv run webapp blog add "$(T)"); echo "$$out"; \
	  path=$$(printf '%s\n' "$$out" | sed -n 's/^已创建：//p'); \
	  if [ -n "$$path" ]; then \
	    echo "编辑: $$path"; \
	    if [ -n "$${EDITOR:-}" ]; then "$$EDITOR" "$$path"; else echo '（未设置 EDITOR，手动编辑后再 make publish）'; fi; \
	  fi

preview:
	uv run webapp blog build
	uv run webapp run

build:
	uv run webapp blog build

publish: build
	$(RSYNC) --delete content/ $(SERVER):$(REMOTE_APP)/content/
	ssh $(SERVER) 'sudo -n chown -R webapp:webapp $(REMOTE_APP)/content && appleyyy blog build'
	@code=$$(ssh $(SERVER) 'curl -sS -o /dev/null -w "%{http_code}" https://$(DOMAIN)/'); \
	  echo "线上首页: $$code"; test "$$code" = 200
	@echo '发布完成。内容变更记得自行 git commit。'

deploy:
	$(RSYNC) --delete $(SYNC_EXCLUDES) ./ $(SERVER):$(REMOTE_APP)/
	ssh $(SERVER) 'sudo -n chown -R webapp:webapp $(REMOTE_APP)'
	ssh $(SERVER) 'sudo -n -u webapp env $(REMOTE_ENV) UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple /usr/local/bin/uv sync --frozen --project $(REMOTE_APP)'
	ssh $(SERVER) 'sudo -n -u webapp env $(REMOTE_ENV) $(REMOTE_APP)/.venv/bin/webapp blog build'
	ssh $(SERVER) 'sudo -n systemctl restart webapp && sleep 2 && sudo -n systemctl is-active webapp'
	@code=$$(ssh $(SERVER) 'curl -sS -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/'); \
	  echo "应用本机: $$code"; test "$$code" = 200
	@code=$$(ssh $(SERVER) 'curl -sS -o /dev/null -w "%{http_code}" https://$(DOMAIN)/'); \
	  echo "线上首页: $$code"; test "$$code" = 200
	@echo '部署完成。代码变更请自行 git commit。'

status:
	@ssh $(SERVER) 'echo "== 服务"; systemctl is-active webapp nginx; \
	  echo "== 磁盘"; df -h / | tail -1; \
	  echo "== 证书"; sudo -n certbot certificates 2>/dev/null | grep -E "Certificate Name|Expiry Date"; \
	  echo "== 最近备份"; ls -lt /srv/appleyyy/backups | head -4; \
	  echo "== 定时器"; systemctl list-timers appleyyy-backup.timer certbot.timer --no-pager | sed -n "1,4p"'

backup:
	ssh $(SERVER) 'sudo -n systemctl start appleyyy-backup.service && ls -lt /srv/appleyyy/backups | head -4'

logs:
	ssh $(SERVER) 'sudo -n journalctl -u webapp -n 50 --no-pager'
