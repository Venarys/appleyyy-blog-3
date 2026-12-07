"""Jinja2 渲染助手。

用原生 Environment 而非 Starlette Jinja2Templates，避免不同版本签名差异；
统一用 render() 返回 HTMLResponse，需要写 cookie 时直接 set_cookie 即可。
"""
import html as _html
import re

import markdown
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from .config import STATIC_DIR, TEMPLATE_DIR

jinja = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


def asset_ver(name: str) -> str:
    """静态资源版本号：取文件 mtime，文件一变 URL 就变，避免浏览器用旧缓存。"""
    try:
        return str(int((STATIC_DIR / name).stat().st_mtime))
    except OSError:
        return "0"


jinja.globals["asset_ver"] = asset_ver


def render(name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    return HTMLResponse(jinja.get_template(name).render(**ctx), status_code=status_code)


def safe_markdown(body: str) -> str:
    """随手记正文：先转义原始 HTML，再渲染 Markdown，最后过滤链接协议。

    笔记全员可见，不能让任意一个账号写出的 <script> 或 javascript: 链接
    在别人浏览器里执行。转义在最前一步，代码块里的尖括号仍会正常显示。
    """
    src = _html.escape(body or "", quote=False)
    out = markdown.markdown(src, extensions=["extra"])

    def guard(m):
        url = m.group(2).strip().lower()
        if url.startswith("//"):
            return f'{m.group(1)}="#"'
        if url.startswith(("http://", "https://", "mailto:", "tel:", "/", "#", "./", "../", "?")):
            return m.group(0)
        return f'{m.group(1)}="#"'

    return re.sub(r'\b(href|src)="([^"]*)"', guard, out, flags=re.I)
