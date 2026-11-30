"""Windows 7 visual styles on windows7themer.com (live WordPress site, 1 request/s).
Posts titled "... Visual Style(s)" only; the download button redirects through download-monitor to the real file.
Dry run: python3 -m sources.windows7themer writes candidates/windows7themer.json."""
import html, json, os, re, time, urllib.error, urllib.parse, urllib.request
from lib import UA, get

APP = "Windows Visual Styles"
SITE = "https://windows7themer.com"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POST = re.compile(r'<h1><a href="([^"]+)"[^>]*>([^<]+)</a></h1>\s*<div class="content-bar">\s*<p class="meta">([^<]*)')
VS = re.compile(r"visual\s*style|msstyles|\bvs\b", re.I)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def location(url):
    """Target of one redirect hop, or None."""
    time.sleep(1)
    op = urllib.request.build_opener(NoRedirect)
    try:
        op.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30)
    except urllib.error.HTTPError as e:
        return e.headers.get("Location")
    except Exception:
        pass
    return None


def date(s):
    for f in ("%B %d, %Y",):
        try:
            return time.strftime("%Y-%m-%d", time.strptime(s.strip(), f))
        except ValueError:
            pass
    return ""


def version(title):
    t = title.lower()
    for k, v in (("windows 8.1", "8.1"), ("windows 8", "8"), ("win 8", "8"), ("windows8", "8"), ("windows 10", "10"),
                 ("vista", "Vista"), ("windows xp", "XP")):
        if k in t:
            return v
    return "7"


NOT_STYLE = re.compile(r"patcher|icon[_ ]?(set|pack)|\.(rmskin|html|exe|msi)(\?|$)|wallpaper|screensaver|cursor|\bboot|rainmeter|gadget|logon", re.I)


def refine(item):
    """Tidy title and author; None when the download is not a visual style (patcher, icon set, Rainmeter skin)."""
    from sources.vsites import clean_title
    dl = item.get("download") or ""
    if NOT_STYLE.search(urllib.parse.unquote(dl.rsplit("/", 1)[-1])):
        return None
    item["title"] = clean_title(re.sub(r"\s+(visual\s*styles?\s*)?theme\b.*$", "", item["title"], flags=re.I)) if re.search(r"visual\s*styles?\s*theme", item["title"], re.I) else clean_title(item["title"])
    m = re.search(r"_by_([A-Za-z0-9-]+?)(?:-d[0-9a-z]{6,7})?\.\w+$", dl, re.I) or re.search(r"by_([A-Za-z0-9]+)(?:-d[0-9a-z]{6,7})?\.\w+$", dl, re.I)
    item["title"] = re.sub(r"\s+(for\s+)?(windows|win)\s*\d+$", "", item["title"], flags=re.I) or item["title"]
    item.pop("extra", None)
    if m:
        item["extra"] = {"Author": m.group(1)}
    return item


def scrape():
    posts, p = {}, 1
    while True:
        t = get(f"{SITE}/category/win7/page/{p}/")
        time.sleep(1)
        found = POST.findall(t or "")
        if not found:
            break
        for url, title, meta in found:
            title = html.unescape(title).strip()
            if VS.search(title):
                posts[url] = (title, date(re.sub(r"<.*", "", meta)))
        p += 1
    print("listing pages", p - 1, "visual style posts", len(posts), flush=True)
    out = []
    for url, (title, d) in posts.items():
        t = get(url)
        time.sleep(1)
        if not t:
            continue
        t = re.sub(r"<script.*?</script>", "", t, flags=re.S)
        body = t[t.find('class="text-box"'):]
        im = re.search(r'<a href="([^"]+)" rel="lightbox"', body)
        dl = re.search(r'class="download-button1" href="([^"]+)"', body)
        link = None
        if dl:
            hop = location(dl.group(1))
            link = location(hop) if hop else None
            link = link or hop
        item = dict(app=APP, id="w7themer-" + re.sub(r"\W+", "-", urllib.parse.urlparse(url).path.strip("/")).lower(),
                    title=title, date=d, tags=[version(title), "Visual Styles"], page=url, preview=im.group(1) if im else None,
                    download=link)
        item = refine(item)
        if item:
            out.append(item)
    return out


if __name__ == "__main__":
    items = scrape()
    os.makedirs(os.path.join(ROOT, "candidates"), exist_ok=True)
    json.dump(items, open(os.path.join(ROOT, "candidates", "windows7themer.json"), "w"), indent=1, ensure_ascii=False, sort_keys=True)
    print(len(items), sum(1 for i in items if i["download"]), "downloads")
