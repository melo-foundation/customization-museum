"""Legacy complete themes (AMO type 2) for Firefox, Thunderbird, SeaMonkey and Mozilla Suite, from Wayback
captures of addons.mozilla.org / update.mozilla.org (2004-2017). Dry run: writes candidates/amothemes.json."""
import html, json, os, random, re, urllib.parse
from collections import Counter
from sources.wayback import Blocked, capture, crawl, fetch
from sources.firefoxthemes import amo_listing, norm_date, update_page

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APPS = {"firefox": "Firefox", "thunderbird": "Thunderbird", "seamonkey": "SeaMonkey", "mozilla": "Mozilla Suite"}
DEBUG = int(os.environ.get("AMO_DEBUG", "0"))
UNLISTED = int(os.environ.get("AMO_UNLISTED", "400"))
HOSTS = ("addons.mozilla.org", "update.mozilla.org", "addons.mozilla.org")
DETAIL = re.compile(r"addons?\.mozilla\.org/(?:[\w-]+/)?(?:(firefox|thunderbird|seamonkey|mozilla)/)?addon/([^/?#]+)", re.I)
OLD = re.compile(r"(?:addons|update)\.mozilla\.org/(?:(?:[\w-]+/)?(themes|extensions)/moreinfo\.php|(?:[\w-]+/)?(?:\w+/)?addon\.php)\?(?:[^#]*&)?id=(\d+)", re.I)


def cdx_all(pattern, extra="", pages=40, size=50000):
    """Paged CDX prefix query -> [(ts, original)]; throttled/cached through wayback.fetch."""
    import urllib.parse as up
    out = []
    for p in range(pages):
        q = ("https://web.archive.org/cdx/search/cdx?url=" + up.quote(pattern, safe="/*:?&=") +
             f"&filter=statuscode:200&collapse=urlkey&fl=timestamp,original&output=json&limit={size}&offset={p * size}" + extra)
        rows = json.loads(fetch(q, timeout=600) or "[]")[1:]
        out += [tuple(r) for r in rows]
        if len(rows) < size:
            break
    return out


def cdx_hit(pattern, codes="200"):
    q = ("https://web.archive.org/cdx/search/cdx?url=" + urllib.parse.quote(pattern, safe="/*:?&=") +
         f"&filter=statuscode:{codes}&collapse=urlkey&fl=timestamp,original&output=json&limit=20")
    rows = json.loads(fetch(q, timeout=300) or "[]")[1:]
    return [tuple(r) for r in rows]


def app_from_url(u):
    m = re.search(r"/(firefox|thunderbird|seamonkey|mozilla)/", u.lower())
    if m:
        return APPS[m.group(1)]
    m = re.search(r"application=(\w+)", u.lower())
    return APPS.get(m.group(1) if m else "", "")


def listing_items(text):
    """-> (ids confirmed by download links, other ids, slugs) found on a type:2 listing page."""
    ids = set(amo_listing(text))
    other, slugs = set(), set()
    for m in DETAIL.finditer(text.replace("&amp;", "&")):
        s = m.group(2)
        (other.add(int(s)) if s.isdigit() else slugs.add(s))
    return ids, other - ids, slugs


def detail(text):
    """Detail page of any era -> dict (fields may be empty). is_theme is a best-effort flag."""
    t = text.replace("&amp;", "&")
    d = {}
    m = (re.search(r'<meta property="og:title" content="([^"]+)"', t) or re.search(r'itemprop="name">([^<]+)<', t) or
         re.search(r'<h3 class="name">\s*(?:<span[^>]*>)?([^<]+)', t) or re.search(r'<h1[^>]*class="addon"[^>]*>\s*(?:<span[^>]*>)?([^<]+)', t) or
         re.search(r"<title>\s*([^<]+?)\s*(?:::|:|\|)", t))
    d["title"] = html.unescape(m.group(1)).strip() if m else ""
    m = re.search(r'class="(?:author|authors)"[^>]*>(?:\s*by\s*)?\s*(?:<[^>]*>\s*)*<a[^>]*href="[^"]*/user/[^"]*"[^>]*>([^<]+)<', t, re.S) or \
        re.search(r'<a[^>]*href="[^"]*/(?:user|users|author)/[^"]*"[^>]*>([^<]+)</a>', t)
    d["author"] = html.unescape(m.group(1)).strip() if m else ""
    m = (re.search(r'<meta (?:property="og:description"|name="description") content="([^"]*)"', t) or
         re.search(r'id="addon-summary"[^>]*>\s*(?:<[^>]*>\s*)*([^<]{5,})', t) or
         re.search(r'class="(?:desc|summary)[^"]*"[^>]*>\s*([^<]{5,})', t) or re.search(r'itemprop="description"[^>]*>\s*([^<]{5,})', t))
    d["description"] = " ".join(html.unescape(m.group(1)).split())[:500] if m else ""
    dates = re.findall(r"(?:Last Updated|Updated|Added|Date Added|Released on|Last updated)\W{0,60}?([A-Z][a-z]+ \d{1,2}, \d{4})", re.sub(r"<[^>]+>", " ", t))
    d["date"] = norm_date(dates[-1]) if dates else ""
    shots = re.findall(r'(?:href|src|data-full)="([^"]*(?:previews?/(?:full|thumbs?|image)|addon_preview|images?/uploads/previews)[^"]*)"', t)
    d["preview"] = next((s for s in shots if "full" in s or "preview" in s), shots[0] if shots else None)
    d["files"] = list(dict.fromkeys(re.findall(r'(?:https?://[^"\s]+)?(/[^"\s]*downloads/file/\d+/[^"\s?]+\.(?:jar|xpi))', t)))
    d["latest"] = list(dict.fromkeys(re.findall(r'(/[^"\s]*downloads/latest/\d+/[^"\s?]*)', t)))
    d["fileurls"] = list(dict.fromkeys(re.findall(r'https?://(?:releases\.mozilla\.org|addons\.cdn\.mozilla\.net|addons\.mozilla\.org)[^"\s?]+\.(?:jar|xpi)', t)))
    m = re.search(r'(?:addon/|downloads/latest/|addon-)(\d+)', t)
    d["id"] = int(m.group(1)) if m else None
    plain = re.sub(r"\s+", " ", t)
    d["is_theme"] = bool(re.search(r'browse/type:2|addontype[^>]{0,20}2|data-type="theme"|class="[^"]*\btheme\b[^"]*"|>\s*Complete Themes?\s*<|:: Themes ::|Theme</', plain)) and "persona" not in d["title"].lower()
    return d


def pick(rows):
    """best capture per id: en-US/no-query, latest."""
    best = {}
    for ts, o in rows:
        k = (not re.search(r"/en-US/", o), "?" in o, -int(ts))
        yield ts, o, k


def scrape():
    random.seed(1)
    patterns = [f"addons.mozilla.org/en-US/{a}/browse/type:2*" for a in APPS] + [f"addons.mozilla.org/{a}/browse/type:2*" for a in APPS] + \
        ["addons.mozilla.org/en-US/firefox/themes/*", "addons.mozilla.org/en-US/firefox/complete-themes/*", "addons.mozilla.org/en-US/firefox/browse/type:2*",
         "addons.mozilla.org/themes/*", "update.mozilla.org/themes/*", "addons.mozilla.org/en-US/thunderbird/themes/*", "addons.mozilla.org/en-US/seamonkey/themes/*"]
    listings, old_theme = [], {}
    for pat in patterns:
        r = cdx_all(pat)
        print("amothemes cdx", pat, len(r), flush=True)
        for ts, o in r:
            m = OLD.search(o.replace("&amp;", "&"))
            if m and (m.group(1) == "themes" or "update.mozilla" in o or "/themes/" in o):
                k = int(m.group(2))
                if k not in old_theme or "vid" in o and "vid" not in old_theme[k][1]:
                    old_theme[k] = (ts, o)
            elif "browse" in o or "themes" in o:
                listings.append((ts, o))
    print("amothemes: listing pages", len(listings), "old theme ids", len(old_theme), flush=True)

    # detail-page index
    pages_id, pages_slug = {}, {}
    for pat in ("addons.mozilla.org/en-US/firefox/addon/*", "addons.mozilla.org/firefox/addon/*", "addons.mozilla.org/en-US/thunderbird/addon/*",
                "addons.mozilla.org/en-US/seamonkey/addon/*", "addons.mozilla.org/en-US/mozilla/addon/*", "addons.mozilla.org/thunderbird/addon/*",
                "addons.mozilla.org/addon.php*", "addons.mozilla.org/en-US/firefox/addons/display/*"):
        r = cdx_all(pat)
        print("amothemes cdx", pat, len(r), flush=True)
        for ts, o in r:
            o2 = o.replace("&amp;", "&")
            m = DETAIL.search(o2)
            m2 = OLD.search(o2)
            if m2:
                key, tgt = int(m2.group(2)), pages_id
            elif m:
                if re.search(r"/addon/[^/]+/(?:reviews|versions|statistics|license|privacy|eula|developers|more|contribute|share|flags|paypal|abuse|evolution|whats)", o2):
                    continue
                s = m.group(2)
                key, tgt = (int(s), pages_id) if s.isdigit() else (s, pages_slug)
            else:
                continue
            k = (not re.search(r"/en-US/", o2), "?" in o2, -int(ts))
            if key not in tgt or k < tgt[key][0]:
                tgt[key] = (k, ts, o)
    print("amothemes: detail ids", len(pages_id), "slugs", len(pages_slug), flush=True)

    # theme ids from listings
    confirmed, other, slugs = {}, set(), set()
    def one(t):
        text = capture(*t) or ""
        return listing_items(text), app_from_url(t[1]), {a: v for a, v in amo_listing(text).items()}
    for t, r in crawl("amothemes listings", listings, one):
        if not r:
            continue
        (ids, oth, sl), app, items = r
        for i in ids:
            confirmed.setdefault(i, dict(app=app, **items[i]))
        other |= oth
        slugs |= sl
    print("amothemes: confirmed", len(confirmed), "listing-other ids", len(other), "slugs", len(slugs), flush=True)

    # fetch detail captures
    todo = {}
    for aid in confirmed:
        if aid in pages_id:
            todo[aid] = (pages_id[aid][1], pages_id[aid][2], True)
    for aid, (ts, o) in old_theme.items():
        todo.setdefault(aid, (ts, o, True))
    for s in sorted(slugs):
        if s in pages_slug:
            todo["slug:" + s] = (pages_slug[s][1], pages_slug[s][2], False)
    for aid in sorted(other):
        if aid in pages_id and aid not in todo:
            todo[aid] = (pages_id[aid][1], pages_id[aid][2], False)
    rest = [a for a in pages_id if a not in todo]
    random.shuffle(rest)
    for aid in rest[:UNLISTED]:
        todo[aid] = (pages_id[aid][1], pages_id[aid][2], False)
    print("amothemes: detail fetches", len(todo), "(confirmed", sum(1 for v in todo.values() if v[2]), ")", flush=True)

    def fetch_detail(item):
        key, (ts, o, conf) = item
        text = capture(ts, o) or ""
        if "moreinfo.php" in o and "update.mozilla" in o:
            p = update_page(text)
            return dict(title=p["title"], date=p["date"], author="", description="", preview=None, files=[], latest=[], fileurls=[], id=key,
                        is_theme=True, raw=text if DEBUG else "") if p else None
        d = detail(text)
        d["raw"] = text if DEBUG else ""
        return d if d["title"] else None

    got = crawl("amothemes details", sorted(todo.items(), key=lambda kv: str(kv[0])), fetch_detail)
    stats = Counter()
    themes = {}
    dumped = Counter()
    for (key, (ts, o, conf)), d in got:
        if not d:
            stats["unparsed"] += 1
            continue
        if DEBUG and dumped[conf] < DEBUG:
            dumped[conf] += 1
            print(f"=== DEBUG conf={conf} {o} -> {({k: v for k, v in d.items() if k != 'raw'})}\n{d['raw'][:1500]}\n...\n{re.sub(chr(10), ' ', d['raw'][len(d['raw'])//3:len(d['raw'])//3+2500])}", flush=True)
        stats["theme" if (conf or d["is_theme"]) else "not-theme"] += 1
        if conf or d["is_theme"]:
            aid = key if isinstance(key, int) else d["id"] or key
            themes[aid] = dict(d, ts=ts, orig=o, conf=conf)
    print("amothemes: detail stats", dict(stats), flush=True)

    skip = set()
    for f in ("atnthemes.json", "firefoxthemes.json"):
        p = os.path.join(ROOT, "data", f)
        if os.path.exists(p):
            for it in json.load(open(p, encoding="utf-8")):
                m = re.search(r"-(\d+)$", it["id"])
                if m:
                    skip.add(int(m.group(1)))
    # file existence
    def files(item):
        aid, t = item
        if not isinstance(aid, int):
            return None
        cand = []
        for f in t["files"]:
            fid = re.search(r"file/(\d+)/", f).group(1)
            cand.append((f"addons.mozilla.org/en-US/firefox/downloads/file/{fid}/*", "200"))
            cand.append((f"addons.mozilla.org/firefox/downloads/file/{fid}/*", "200"))
        cand += [(f"releases.mozilla.org/pub/mozilla.org/addons/{aid}/*", "200"), (f"addons.cdn.mozilla.net/user-media/addons/{aid}/*", "200"),
                 (f"addons.mozilla.org/en-US/firefox/downloads/latest/{aid}/*", "200"), (f"addons.mozilla.org/en-US/firefox/downloads/latest/{aid}/*", "302")]
        for pat, code in cand:
            for ts, o in cdx_hit(pat, code):
                if re.search(r"\.(jar|xpi)(\?|$)|/downloads/latest/", o):
                    return o
        for u in t["fileurls"]:
            if cdx_hit(re.sub(r"^https?://", "", u).split("?")[0], "200"):
                return u
        return None
    jobs = [(a, t) for a, t in sorted(themes.items(), key=lambda kv: str(kv[0])) if a not in skip]
    dl = dict((a, r) for (a, _), r in crawl("amothemes files", jobs, files))

    out = []
    for aid, t in sorted(themes.items(), key=lambda kv: str(kv[0])):
        if aid in skip:
            continue
        app = app_from_url(t["orig"]) or confirmed.get(aid, {}).get("app") or "Firefox"
        prev = t["preview"] or (confirmed.get(aid) or {}).get("icon")
        if prev and prev.startswith("/"):
            prev = "https://addons.mozilla.org" + prev
        page = t["orig"] if "update.mozilla" in t["orig"] else f"https://addons.mozilla.org/en-US/{ {v: k for k, v in APPS.items()}[app] }/addon/{aid}/"
        out.append(dict(app=app, id=f"amotheme-{aid}", title=t["title"], date=t["date"], tags=["Themes"], page=page, preview=prev,
                        download=dl.get(aid), description=t["description"], extra={k: v for k, v in dict(Author=t["author"]).items() if v}))
    print("per app:", dict(Counter(o["app"] for o in out)), "downloads:", sum(1 for o in out if o["download"]), "of", len(out), flush=True)
    for o in random.sample(out, min(40, len(out))):
        print("SAMPLE", o["app"], "|", o["title"][:50], "|", o["extra"].get("Author", ""), "|", o["date"], "|", o["page"], "|", o["preview"], "|", o["download"], flush=True)
    if os.environ.get("AMO_PUBLISH") != "1":
        os.makedirs(os.path.join(ROOT, "candidates"), exist_ok=True)
        with open(os.path.join(ROOT, "candidates", "amothemes.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, ensure_ascii=False, sort_keys=True)
        print(f"dry run: {len(out)} candidates written to candidates/amothemes.json (not published)", flush=True)
        return []
    return out
