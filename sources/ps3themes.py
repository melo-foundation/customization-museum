"""PlayStation 3 themes (.p3t) from ps3-themes.com, read through its WordPress API."""
import html, json, re
from lib import get

API = "http://www.ps3-themes.com/wp-json/wp/v2/posts?per_page=100&page={}&_fields=id,date,link,title,content,excerpt"


def plain(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).split()


def parse(post):
    body = (post.get("content") or {}).get("rendered") or ""
    dl = re.search(r'href="(https?://download\.ps3-themes\.com/[^"]+\.p3t)"', body, re.I) or re.search(r'href="([^"]+\.p3t)"', body, re.I)
    if not dl:
        return None
    img = re.search(r'<img[^>]+src="([^"]+)"', body)
    by = " ".join(plain((post.get("excerpt") or {}).get("rendered")))
    item = dict(
        app="PlayStation 3", id=f"ps3themes-{post['id']}", title=" ".join(plain(post["title"]["rendered"])) or f"Theme {post['id']}",
        date=(post.get("date") or "")[:10], page=post["link"], preview=img.group(1) if img else None,
        download=html.unescape(dl.group(1)), tags=["Themes"])
    m = re.match(r"(?:Theme )?by (.+)", by, re.I)
    if m:
        item["extra"] = {"Author": m.group(1).strip()[:100]}
    return item


def scrape():
    out, seen = [], set()
    for n in range(1, 1000):
        try:
            text = get(API.format(n), timeout=120)
        except RuntimeError as e:
            print("ps3themes:", e)
            break
        posts = json.loads(text) if text and text.lstrip().startswith("[") else []
        if not posts:
            break
        for p in posts:
            it = parse(p)
            if it and it["download"] not in seen:
                seen.add(it["download"])
                out.append(it)
    print("ps3themes:", len(out), "themes")
    return out
