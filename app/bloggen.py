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
from collections import OrderedDict
from pathlib import Path

import markdown
import yaml

from .config import CONTENT_DIR, DIST_DIR
from .templating import jinja

_FM = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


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
    html = markdown.markdown(body, extensions=["extra"])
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
        "has_math": False,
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
