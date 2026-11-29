"""Pale Moon complete themes: addons.palemoon.org/themes/ (Phoebus). Personas excluded."""
import html, json, re, time, urllib.request
from lib import UA

BASE = "https://addons.palemoon.org"


def fetch(path):
    time.sleep(1)
    return urllib.request.urlopen(urllib.request.Request(BASE + path, headers={"User-Agent": UA}), timeout=60).read().decode("utf-8", "replace")


def txt(s):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", s)).split())


def detail(slug):
    t = fetch(f"/addon/{slug}/")
    body = t.split("PM-Content-Body", 1)[-1]
    title = re.search(r"<h1>(.*?)</h1>", body, re.S)
    author = re.search(r"By:\s*([^<]+)", body)
    side = txt(t.split("Release Information", 1)[-1].split("Resources", 1)[0]) if "Release Information" in t else ""
    ver = re.search(r"Version ([\w.\-]+)", side)
    upd = re.search(r"Updated on ([A-Z][a-z]+ \d+, \d{4})", side)
    comp = re.search(r"Compatibility (.*?)(?: License|$)", side)
    dl = re.search(r'href="(/\?component=download[^"]*)"', body)
    prev = re.search(r'<img src="(/datastore/addons/[^"]*preview[^"]*)"', body)
    icon = re.search(r'<img src="(/datastore/addons/[^"]*icon[^"]*)"', body)
    date = ""
    if upd:
        import datetime
        date = datetime.datetime.strptime(upd.group(1), "%B %d, %Y").strftime("%Y-%m-%d")
    comp = comp.group(1).strip() if comp else ""
    return dict(app="Pale Moon", id=f"palemoon-{slug}", title=txt(title.group(1)) if title else slug, date=date,
                tags=["Skins & Themes"] + ([comp] if comp else []),
                page=f"{BASE}/addon/{slug}/",
                preview=BASE + (prev or icon).group(1) if (prev or icon) else None,
                download=BASE + html.unescape(dl.group(1)) if dl else None,
                extra={"Author": author.group(1).strip() if author else "", "Versions": comp if comp else "",
                       "Version": ver.group(1) if ver else ""})


def scrape():
    slugs = sorted(set(re.findall(r'href="/addon/([^"/]+)/"', fetch("/themes/"))))
    return [detail(s) for s in slugs]


if __name__ == "__main__":
    items = scrape()
    json.dump(items, open("candidates/palemoon.json", "w"), indent=1, ensure_ascii=False)
    print(len(items))
