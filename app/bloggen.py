"""自研极简静态博客生成器：md + legacy HTML -> dist/ 纯静态页面。

零 Node 构建链。tag 即分类，搜索索引在构建时产出，前端 JS 过滤。
两类来源合并后按日期排序：
  - content/posts/*.md      新写的 Markdown 文章
  - content/legacy/*.html   从老博客导入的正文片段（manifest.json 提供元信息）
"""
from __future__ import annotations

import json
import re
import shutil
import xml.etree.ElementTree as etree
from collections import OrderedDict
from pathlib import Path

import markdown
import yaml
from markdown.extensions import Extension
from markdown.extensions.codehilite import CodeHiliteExtension
from markdown.inlinepatterns import InlineProcessor
from markdown.util import AtomicString
from pygments.formatters import HtmlFormatter

from .config import CONTENT_DIR, DIST_DIR
from .templating import jinja

_FM = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
# 公式检测与保护：MathJax 支持 $...$ / $$...$$ / \(...\) / \[...\]
_MATH_RE = re.compile(
    r"\$\$.+?\$\$|(?<!\$)\$(?!\$)[^$\n]+?\$(?!\$)|\\\[.+?\\\]|\\\(.+?\\\)",
    re.S,
)


class _MathProcessor(InlineProcessor):
    """把公式包进 span 并标成 AtomicString，避免 * 和 _ 被当成强调。"""

    def handleMatch(self, m, data):
        el = etree.Element("span")
        el.set("class", "math")
        el.text = AtomicString(m.group(0))
        return el, m.start(0), m.end(0)


class _MathExtension(Extension):
    def extendMarkdown(self, md):
        md.inlinePatterns.register(
            _MathProcessor(r"\\\[(.+?)\\\]", md), "math-display-bracket", 108
        )
        md.inlinePatterns.register(
            _MathProcessor(r"\$\$(.+?)\$\$", md), "math-display-dollar", 107
        )
        md.inlinePatterns.register(
            _MathProcessor(r"\\\((.+?)\\\)", md), "math-inline-paren", 106
        )
        md.inlinePatterns.register(
            _MathProcessor(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$(?!\$)", md),
            "math-inline-dollar",
            105,
        )


# Pygments 短类名 -> 老站 CSS 认识的长类名，配色沿用 app.css
_TOKEN_CLASSES = {
    "k": "keyword", "kc": "keyword", "kd": "keyword", "kn": "keyword",
    "kp": "keyword", "kr": "keyword", "kt": "keyword", "ow": "keyword",
    "nb": "built_in", "bp": "built_in",
    "nc": "type", "nn": "type",
    "nf": "function", "fm": "function", "nd": "function",
    "s": "string", "s1": "string", "s2": "string", "sa": "string",
    "sb": "string", "sc": "string", "sd": "string", "se": "string",
    "sh": "string", "si": "string", "sx": "string", "sr": "string",
    "ss": "string",
    "m": "number", "mb": "number", "mf": "number", "mh": "number",
    "mi": "number", "mo": "number", "il": "number", "no": "number",
    "c": "comment", "c1": "comment", "cm": "comment", "cs": "comment",
    "cp": "comment", "ch": "comment",
    "ne": "title",
}


class _FigureFormatter(HtmlFormatter):
    """输出老站的 figure.highlight 表格结构，复用现有 CSS 与复制按钮。"""

    def __init__(self, **options):
        options["nowrap"] = True
        options["linenos"] = False
        super().__init__(**options)

    def _get_css_class(self, ttype):
        cls = super()._get_css_class(ttype)
        return _TOKEN_CLASSES.get(cls, cls)

    def format(self, tokensource, outfile):
        rows = list(self._format_lines(tokensource))
        lines = [row[1][:-1] if row[1].endswith("\n") else row[1] for row in rows]
        if lines and lines[-1] == "":
            lines.pop()
        if not lines:
            lines = [""]
        lang = self.options.get("lang_str") or ""
        if lang.startswith("language-"):
            lang = lang[len("language-"):]
        lang = re.sub(r"[^\w+#.-]", "", lang) or "plaintext"
        if lang == "text":
            lang = "plaintext"
        gutter = "<br>".join(
            f'<span class="line">{i}</span>' for i in range(1, len(lines) + 1)
        )
        code = "<br>".join(f'<span class="line">{line}</span>' for line in lines)
        outfile.write(
            f'<figure class="highlight {lang}"><table><tr>'
            f'<td class="gutter"><pre>{gutter}</pre></td>'
            f'<td class="code"><pre>{code}</pre></td>'
            f'</tr></table></figure>'
        )


def _render_md(body: str) -> tuple[str, bool]:
    """渲染 Markdown 正文，返回 (html, 是否含公式)。"""
    html = markdown.markdown(
        body,
        extensions=[
            "extra",
            _MathExtension(),
            CodeHiliteExtension(pygments_formatter=_FigureFormatter, guess_lang=False),
        ],
    )
    return html, bool(_MATH_RE.search(body))


def _time_of(meta: dict) -> str:
    """frontmatter 的 time：合法 HH:MM 原样用；XX:XX 占位或不填都用 XX:XX。

    YAML 1.1 会把未加引号的 HH:MM 当成六十进制整数解析（如 20:31 -> 1231），
    这里把这种整数还原成 HH:MM，避免用户写的时间丢失变成 XX:XX。
    """
    v = meta.get("time")
    if isinstance(v, bool):  # bool 是 int 的子类，先排除
        v = ""
    if isinstance(v, int):
        # 二十小时制以内、分钟合法才还原，其余视为无效
        hh, mm = divmod(v, 60)
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{hh:02d}:{mm:02d}"
        return "XX:XX"
    s = str(v or "").strip()
    if s == "XX:XX" or _TIME_RE.match(s):
        return s
    return "XX:XX"


def _parse_md(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    m = _FM.match(text)
    meta = (yaml.safe_load(m.group(1)) or {}) if m else {}
    body = m.group(2) if m else text
    if not isinstance(meta, dict):
        meta = {}
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    html, has_math = _render_md(body)
    plain = _TAG_RE.sub("", html)
    slug = str(meta.get("slug") or path.stem)
    return {
        "title": str(meta.get("title") or path.stem),
        "date": str(meta.get("date") or path.stem[:10]),
        "time": _time_of(meta),
        "tags": [{"name": str(t), "slug": str(t)} for t in tags],
        "slug": slug,
        "html": html,
        "summary": " ".join(plain.split())[:140],
        "url": f"/posts/{slug}/",
        "is_page": False,
        "is_legacy": False,
        "has_math": has_math,
        "category": "",
        "note": "",
    }


def _parse_legacy() -> list[dict]:
    mpath = CONTENT_DIR / "legacy" / "manifest.json"
    if not mpath.exists():
        return []
    out = []
    for item in json.loads(mpath.read_text(encoding="utf-8")):
        body_file = CONTENT_DIR / "legacy" / f"{item['slug']}.html"
        body = body_file.read_text(encoding="utf-8") if body_file.exists() else ""
        plain = _TAG_RE.sub("", body)
        out.append(
            {
                "title": item["title"],
                "date": item["date"],
                "time": item.get("time") or "XX:XX",
                "tags": item.get("tags") or [],
                "slug": item["slug"],
                "html": body,
                "summary": " ".join(plain.split())[:140],
                "url": f"/posts/{item['slug']}/",
                "is_page": False,
                "is_legacy": True,
                "has_math": bool(item.get("has_math")),
                "category": item.get("category") or "",
                "note": item.get("note") or "",
            }
        )
    return out


def _parse(path: Path, is_page: bool = False) -> dict:
    p = _parse_md(path)
    p["is_page"] = is_page
    return p


def _write(rel: str, html: str) -> None:
    out = DIST_DIR / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")


def build() -> int:
    posts = [_parse_md(p) for p in sorted((CONTENT_DIR / "posts").glob("*.md"))]
    posts += _parse_legacy()
    # 同一天内按时间倒序；XX:XX（不确定）视为 00:00，排在该天最后
    posts.sort(
        key=lambda x: (x["date"], "00:00" if x["time"] == "XX:XX" else x["time"], x["slug"]),
        reverse=True,
    )

    about_path = CONTENT_DIR / "about.md"
    about = _parse(about_path, is_page=True) if about_path.exists() else None

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    # content/posts 下的非 md 条目是文章共享资源（图片、附件、Jupyter 导出的
    # *_files/ 目录）。只拷到正文引用了它的文章，md 里的相对路径才能原样生效；
    # 全量重建时一并刷新，不依赖 dist 里残留的文件。
    assets = [p for p in (CONTENT_DIR / "posts").iterdir()
              if not p.name.endswith(".md")]
    for p in posts:
        owned = [a for a in assets if a.name in p["html"]]
        if not owned:
            continue
        dest = DIST_DIR / "posts" / p["slug"]
        dest.mkdir(parents=True, exist_ok=True)
        for a in owned:
            if a.is_dir():
                shutil.copytree(a, dest / a.name, dirs_exist_ok=True)
            else:
                shutil.copy2(a, dest / a.name)

    stats = {
        "posts": len(posts),
        "tags": len({t["slug"] for p in posts for t in p["tags"]}),
        "legacy": sum(1 for p in posts if p["is_legacy"]),
    }
    common = {"site_title": "appleyyy", "about": about, "stats": stats}

    for p in posts:
        _write(
            f"posts/{p['slug']}/index.html",
            jinja.get_template("blog_post.html").render(post=p, **common),
        )

    _write(
        "index.html",
        jinja.get_template("blog_list.html").render(
            title="文章", posts=posts, grouped=None, active="home", **common
        ),
    )

    groups: OrderedDict[str, list[dict]] = OrderedDict()
    for p in posts:
        groups.setdefault(p["date"][:7], []).append(p)
    _write(
        "archive/index.html",
        jinja.get_template("blog_list.html").render(
            title="归档", posts=posts, grouped=list(groups.items()), active="archive", **common
        ),
    )

    tag_map: dict[str, dict] = {}
    for p in posts:
        for t in p["tags"]:
            e = tag_map.setdefault(t["slug"], {"name": t["name"], "posts": []})
            e["posts"].append(p)
    for slug, e in tag_map.items():
        _write(
            f"tags/{slug}/index.html",
            jinja.get_template("blog_list.html").render(
                title=f"标签：{e['name']}",
                posts=e["posts"],
                grouped=None,
                active="tags",
                **common,
            ),
        )
    _write(
        "tags/index.html",
        jinja.get_template("blog_list.html").render(
            title="标签",
            posts=[],
            grouped=None,
            active="tags",
            tag_list=[(e["name"], e["posts"], slug) for slug, e in
                      sorted(tag_map.items(), key=lambda kv: kv[1]["name"])],
            **common,
        ),
    )

    _write(
        "about/index.html",
        jinja.get_template("blog_post.html").render(
            post=about
            or {"title": "个人介绍", "html": "<p>还没有填写。</p>", "is_page": True},
            **common,
        ),
    )

    _write(
        "search.html",
        jinja.get_template("blog_search.html").render(title="搜索", active="search", **common),
    )

    index = [
        {
            "title": p["title"],
            "date": p["date"],
            "time": p["time"],
            "tags": [t["name"] for t in p["tags"]],
            "tag_links": p["tags"],
            "url": p["url"],
            "summary": p["summary"],
        }
        for p in posts
    ]
    (DIST_DIR / "search-index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return len(posts)
