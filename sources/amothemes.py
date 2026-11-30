"""Legacy complete themes (AMO type 2) for Firefox, Thunderbird and SeaMonkey, from Wayback captures of the
addons.mozilla.org theme listings (2008-2018) and detail pages. Dry run: writes candidates/amothemes.json."""
import datetime, html, json, os, random, re, urllib.parse
from collections import Counter
from sources.wayback import capture, crawl, fetch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AMO = "https://addons.mozilla.org"
APPS = {"firefox": "Firefox", "thunderbird": "Thunderbird", "seamonkey": "SeaMonkey", "mozilla": "Mozilla Suite"}
LISTINGS = [f"addons.mozilla.org/en-US/{a}/complete-themes/*" for a in ("firefox", "thunderbird", "seamonkey")] + \
    [f"addons.mozilla.org/en-US/{a}/browse/type:2*" for a in ("firefox", "thunderbird", "seamonkey", "mozilla")]


def clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())


def absurl(u, base=AMO):
    return urllib.parse.urljoin(base, html.unescape(u)) if u else None


def mod_date(u):
    m = re.search(r"modified=(\d{9,10})", u or "")
    return datetime.datetime.fromtimestamp(int(m.group(1)), datetime.timezone.utc).strftime("%Y-%m-%d") if m else ""


def listing_items(text):
    """Any AMO theme listing era (2008-2018) -> {id: dict(title, author, description, preview, files, latest, slug)}."""
    out = {}
    for b in re.split(r'(?=<div class="hovercard addon theme">)', text)[1:]:  # 2011-2018
        m = re.search(r'data-addon="(\d+)"', b)
        if not m:
            continue
        s = re.search(r'href="/[\w-]+/\w+/addon/([^/"?]+)', b)
        t = re.search(r"<h3>(.*?)</h3>", b, re.S)
        img = re.search(r'<img src="([^"]*previews/thumbs/[^"]+)"', b)
        by = re.search(r'<div class="byline">(.*?)</div>', b, re.S)
        pre = b[:by.start()] if by else b
        desc = clean(re.sub(r"<br\s*/?>\s*<br\s*/?>\s*<a [^>]*>View other versions</a>", "", pre.rsplit("</div>", 1)[-1]))
        out[int(m.group(1))] = dict(
            slug=s.group(1) if s else "", title=clean(t.group(1)) if t else "", author=", ".join(clean(a) for a in re.findall(r"<a [^>]*>(.*?)</a>", by.group(1), re.S)) if by else "",
            description=desc, preview=img.group(1).replace("/thumbs/", "/full/") if img else None,
            files=list(dict.fromkeys(re.findall(r'href="(https?://[^"?]*/downloads/file/\d+/[^"?]+\.(?:jar|xpi))', b))),
            latest=list(dict.fromkeys(re.findall(r'href="(/[^"?]*/downloads/latest/\d+/[^"?]*)', b))))
    for b in re.split(r'(?=<li class="thumb )', text)[1:]:  # 2010
        m = re.search(r'id="addon-(\d+)"', b)
        t = re.search(r'<h4 class="name"><a [^>]*>(.*?)</a>', b, re.S)
        img = re.search(r'<img src="(/[^"]*images/t/[^"]+)"', b)
        if m and t:
            out.setdefault(int(m.group(1)), dict(slug="", title=clean(t.group(1)), author="", description="", preview=absurl(img.group(1)) if img else None, files=[], latest=[]))
    for b in re.split(r'(?=<div id="install-\d+-\w+" class="install install-container">)', text)[1:]:  # 2008-2009
        m = re.search(r'/downloads/latest/(\d+)/', b) or re.search(r'href="/[\w-]+/\w+/addon/(\d+)"', b)
        n = re.search(r'addonName="([^"]*)"', b)
        if not (m and n):
            continue
        by = re.search(r'by <a href="[^"]*user/[^"]*"[^>]*>([^<]+)</a>', b)
        d = re.search(r"<blockquote[^>]*>(.*?)</blockquote>", b, re.S)
        ic = re.search(r'addonIcon="([^"]*)"', b)
        out.setdefault(int(m.group(1)), dict(
            slug="", title=clean(n.group(1)), author=clean(by.group(1)) if by else "", description=clean(d.group(1)) if d else "",
            preview=absurl(ic.group(1)) if ic and "theme.png" not in ic.group(1) else None, files=[],
            latest=list(dict.fromkeys(re.findall(r'href="(/[^"?]*/downloads/latest/\d+/[^"?]*)', b)))[:1]))
    return out


def detail_date(text):
    m = re.search(r'<time datetime="(\d{4}-\d\d-\d\d)', text or "")
    return m.group(1) if m else ""


def app_of(u):
    m = re.search(r"/(firefox|thunderbird|seamonkey|mozilla)/", u.lower())
    return APPS[m.group(1)] if m else "Firefox"


def cdx_hit(pattern, codes="200", limit=30):
    q = ("https://web.archive.org/cdx/search/cdx?url=" + urllib.parse.quote(pattern, safe="/*:?&=") +
         f"&filter=statuscode:{codes}&collapse=urlkey&fl=timestamp,original&output=json&limit={limit}")
    return [tuple(r) for r in json.loads(fetch(q, timeout=300) or "[]")[1:]]


def cdx_prefix(pattern):
    return [tuple(r) for r in json.loads(fetch("https://web.archive.org/cdx/search/cdx?url=" + urllib.parse.quote(pattern, safe="/*:?&=") +
            "&filter=statuscode:200&collapse=urlkey&fl=timestamp,original&output=json&limit=20000", timeout=600) or "[]")[1:]]


def find_file(aid, t):
    cands = []
    for f in t["files"]:
        fid = re.search(r"file/(\d+)/", f).group(1)
        cands += [(f"addons.mozilla.org/firefox/downloads/file/{fid}/*", "200"), (f"addons.mozilla.org/en-US/firefox/downloads/file/{fid}/*", "200")]
    cands += [(f"addons.cdn.mozilla.net/user-media/addons/{aid}/*", "200"), (f"releases.mozilla.org/pub/mozilla.org/addons/{aid}/*", "200")]
    app = t["app"]
    cands += [(f"addons.mozilla.org/{a}/downloads/latest/{aid}/*", c) for a in ("en-US/" + {"Firefox": "firefox", "Thunderbird": "thunderbird", "SeaMonkey": "seamonkey"}.get(app, "firefox"), {"Firefox": "firefox", "Thunderbird": "thunderbird", "SeaMonkey": "seamonkey"}.get(app, "firefox")) for c in ("200", "302")]
    for pat, code in cands:
        rows = [(ts, o) for ts, o in cdx_hit(pat, code) if re.search(r"\.(jar|xpi)(\?|$)|/downloads/latest/", o)]
        rows.sort(key=lambda r: (not re.search(r"\.(jar|xpi)", r[1]), "platform" in r[1], r[0]))
        if rows:
            return rows[0][1]
    return None


def scrape():
    random.seed(1)
    rows = []
    for pat in LISTINGS:
        r = cdx_prefix(pat)
        r = [(ts, o) for ts, o in r if "format:" not in o and "rss" not in o.lower()]
        print("amothemes cdx", pat, len(r), flush=True)
        rows += r
    items, seen = {}, Counter()

    def one(t):
        return listing_items(capture(*t) or "")
    for (ts, o), res in crawl("amothemes listings", sorted(rows), one):
        app = app_of(o)
        for aid, d in (res or {}).items():
            seen[app] += 1
            cur = items.setdefault((app, aid), dict(d, app=app, ts=ts, orig=o, files=[], latest=[]))
            for k in ("title", "author", "description", "preview", "slug"):
                if not cur.get(k) and d.get(k):
                    cur[k] = d[k]
            if len(d.get("description", "")) > len(cur.get("description", "")):
                cur["description"] = d["description"]
            cur["files"] = list(dict.fromkeys(cur["files"] + d.get("files", [])))
            cur["latest"] = list(dict.fromkeys(cur["latest"] + d.get("latest", [])))
            if ts > cur["ts"] and d.get("slug"):
                cur["ts"], cur["orig"] = ts, o
    print("amothemes: ids", dict(Counter(a for a, _ in items)), flush=True)

    skip = set()
    for f in ("atnthemes.json", "firefoxthemes.json"):
        p = os.path.join(ROOT, "data", f)
        if os.path.exists(p):
            for it in json.load(open(p, encoding="utf-8")):
                m = re.search(r"-(\d+)$", it["id"])
                if m:
                    skip.add((it["app"], int(m.group(1))))
    todo = {k: v for k, v in items.items() if k not in skip and v["title"]}
    print("amothemes: after dedupe", len(todo), "skipped", len(items) - len(todo), flush=True)

    def dated(kv):
        (app, aid), t = kv
        key = {v: k for k, v in APPS.items()}[app]
        for ident in ([t["slug"]] if t["slug"] else []) + [str(aid)]:
            url = f"{AMO}/en-US/{key}/addon/{ident}/"
            d = detail_date(fetch(f"https://web.archive.org/web/{t['ts']}id_/{url}"))
            if d:
                return d
        return ""
    files = {}
    for kv, f in crawl("amothemes files", sorted(todo.items(), key=lambda kv: (kv[0][1], kv[0][0])), lambda kv: find_file(kv[0][1], kv[1])):
        files[kv[0]] = f

    # dated pages first for the newer era (listing has slugs), old-era ids best effort
    order = sorted(todo.items(), key=lambda kv: (not kv[1]["slug"], kv[0][1]))
    dates = {}
    for kv, d in crawl("amothemes dates", order, dated):
        dates[kv[0]] = d
    out = []
    inv = {v: k for k, v in APPS.items()}
    for (app, aid), t in sorted(todo.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        date = dates.get((app, aid)) or mod_date(t["preview"])
        slug = t["slug"] or str(aid)
        out.append(dict(app=app, id=f"amotheme-{inv[app]}-{aid}", title=t["title"], date=date, tags=["Themes"],
                        page=f"{AMO}/en-US/{inv[app]}/addon/{slug}/", preview=t["preview"], download=files.get((app, aid)),
                        description=t["description"][:500], extra={k: v for k, v in dict(Author=t["author"]).items() if v}))
    print("per app:", dict(Counter(o["app"] for o in out)), "downloads:", sum(1 for o in out if o["download"]), "of", len(out),
          "previews:", sum(1 for o in out if o["preview"]), "dates:", sum(1 for o in out if o["date"]), flush=True)
    for app in APPS.values():
        pool = [o for o in out if o["app"] == app]
        for o in random.sample(pool, min(40, len(pool))):
            print("SAMPLE", app, "|", o["title"][:40], "|", o["extra"].get("Author", ""), "|", o["date"], "|", o["page"], "|", (o["preview"] or "")[-40:], "|", o["download"], flush=True)
    if os.environ.get("AMO_PUBLISH") != "1":
        os.makedirs(os.path.join(ROOT, "candidates"), exist_ok=True)
        with open(os.path.join(ROOT, "candidates", "amothemes.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, ensure_ascii=False, sort_keys=True)
        print(f"dry run: {len(out)} candidates written to candidates/amothemes.json (not published)", flush=True)
        return []
    return out
