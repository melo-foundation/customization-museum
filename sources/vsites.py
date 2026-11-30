"""Windows visual-style / desktop-theme blogs rebuilt from Wayback captures (Actions only; dry run writes candidates/<name>.json):
desktopthemesco = desktopthemes.co, windowsthemesfree = windowsthemesfree.com (2012-2015 posts), temas7 = 7temas.com.
windows7themer.com is live and has its own module. Candidates are deduped against data/*_msstyles.json, seventhemes.json, deviantart_*.json."""
import glob, html, json, os, re, urllib.parse
from collections import Counter
from sources.wayback import capture, cdx, crawl, fetch
from sources.mswindowsthemes import finish, ROOT

VS, DT = "Windows Visual Styles", "Windows Desktop Themes"
PT_MONTH = {m: i + 1 for i, m in enumerate("janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split())}
BOILER = re.compile(r"excellent (desktop theme|visual style)|you can download .* for free here|is one of the most downloaded", re.I)
FILE = re.compile(r"\.(rar|zip|7z|exe|msi|msstyles|theme|themepack|deskthemepack)(\?|$)", re.I)
HOSTS = re.compile(r"deviantart\.com|mediafire|4shared|megaupload|rapidshare|zippyshare|depositfiles|box\.net|dropbox|mega\.nz|drive\.google|sendspace|filefactory|hotfile|ifile|uploaded\.|minus\.com|zshare|filesonic|fileserve|sharebeast|wikisend|1fichier|ge\.tt|gigapeta|turbobit|badongo|filestube", re.I)


def text_of(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def strip_noise(t):
    return re.sub(r"<script.*?</script>|<style.*?</style>|<!--.*?-->", "", t, flags=re.S)


def clean_title(t):
    """Drop the site's generic suffixes ("... Visual Style Windows XP", "for Windows 7 Visual Styles")."""
    t = text_of(t)
    rx = re.compile(r"[\s\-–:]+(?:(?:for|para|de)\s+)?(?:windows\s*(?:xp|vista|7|8\.1|8|10)|win\s*7|xp|vista|win7|windows7|windows8)?\s*(?:visual\s*styles?|vs|msstyles|theme|skin)\s*(?:(?:for|para)\s+)?(?:windows\s*)?(?:xp|vista|7|8\.1|8|10)?\s*$", re.I)
    for _ in range(3):
        n = rx.sub("", t).strip(" -–:")
        if not n or n == t:
            break
        t = n
    return t or "?"


def version(*texts):
    t = " ".join(texts).lower()
    for rx, v in ((r"windows\s*11|win\s*11|w11", "11"), (r"windows\s*10|win\s*10|w10", "10"), (r"8\.1", "8.1"), (r"windows\s*8|win\s*8|windows8|win8", "8"),
                  (r"windows\s*7|win\s*7|windows7|win7|seven|\b7\b", "7"), (r"vista|longhorn", "Vista"), (r"\bxp\b|windows\s*xp|winxp", "XP")):
        if re.search(rx, t):
            return v
    return None


def kind(text, title):
    """App for a post: visual style unless it is a .theme/.themepack wallpaper pack."""
    t = (title + " " + text).lower()
    if re.search(r"visual\s*style|msstyles|estilo visual|\.msstyles|skin pack", t):
        return VS
    if re.search(r"themepack|\.theme\b|wallpapers?|papéis? de parede|papel de parede|desktop theme", t):
        return DT
    return VS


def norm(s):
    s = re.sub(r"[^a-z0-9]+", " ", text_of(s).lower())
    s = re.sub(r"\b(windows|win|visual|styles?|theme|themes|for|the|by|vs|xp|vista|7|8|10|1)\b", " ", s)
    return re.sub(r"\s+", "", s)


def known():
    """{(norm title, norm author)} and {norm title} of what the museum already has."""
    pairs, titles = set(), set()
    for f in glob.glob(os.path.join(ROOT, "data", "*_msstyles.json")) + [os.path.join(ROOT, "data", "seventhemes.json")] + glob.glob(os.path.join(ROOT, "data", "deviantart_*.json")):
        try:
            for i in json.load(open(f, encoding="utf-8")):
                if i.get("app") in (VS, DT):
                    a = norm((i.get("extra") or {}).get("Author", ""))
                    pairs.add((norm(i["title"]), a))
                    titles.add(norm(i["title"]))
        except (OSError, ValueError):
            pass
    return pairs, titles


def dedupe(items, name):
    pairs, titles = known()
    keep, dup, maybe = [], 0, 0
    for i in items:
        a = norm((i.get("extra") or {}).get("Author", ""))
        t = norm(i["title"])
        if a and (t, a) in pairs:
            dup += 1
            continue
        if t in titles:
            maybe += 1
        keep.append(i)
    print(f"{name}: dropped {dup} already in data/ (title+author); {maybe} kept with a title-only match", flush=True)
    return keep


def ym(url):
    m = re.search(r"/(20\d\d)/(\d\d)/", url or "")
    return m.group(0).strip("/").replace("/", "-") if m else ""


def first_img(block, base):
    for m in re.finditer(r"""<img[^>]+src=["']([^"']+)["']""", block or ""):
        s = html.unescape(m.group(1))
        if not re.search(r"spacer|pixel|logo|icon|arrow|button|avatar|gravatar|emoji|banner|captcha|/ads?[/.]", s.rsplit("/", 1)[-1] + " " + s, re.I):
            return urllib.parse.urljoin(base, s)
    return None


def norm_url(u):
    u = re.sub(r"^https?://(www\.)?", "", u.split("#")[0]).rstrip("/")
    return u.lower()


def posts(pattern, ok, limit=200000):
    """{normalized url: (ts, url)} of captured pages whose path passes ok()."""
    rows = {}
    for ts, orig in cdx(pattern, f"&limit={limit}"):
        p = urllib.parse.urlparse(orig)
        if p.query or not ok(p.path):
            continue
        rows.setdefault(norm_url(orig), (ts, orig))
    print("cdx", pattern, len(rows), "pages", flush=True)
    return sorted(rows.values())


# ---------------------------------------------------------------- desktopthemes.co
DT_SKIP = re.compile(r"^/(category|tag|author|page|wp-[a-z]+|feed|comments|search|sitemap|contact|about|privacy|dmca|submit|disclaimer|terms|blog|\d{4})(/|$)", re.I)


def parse_desktopthemes(text, url):
    t = strip_noise(text)
    m = re.search(r'<div id="post-(\d+)" class="([^"]*)"', t)
    if not m or "info-box" not in t:
        return None
    cls = m.group(2)
    cats = re.findall(r"category-([\w-]+)", cls)
    if not set(cats) & {"visualstyles", "winxp", "win7", "vista", "windows-8"} or "ubuntu" in cats:
        return None
    title = (re.search(r'class="themebtr">\s*(.*?)\s*</', t, re.S) or re.search(r"<title>([^<]*?)\s*@\s*Desktop Themes", t) or [0, ""])[1]
    title = text_of(title)
    if not title:
        return None
    body = (re.search(r'class="entry entry-content">(.*?)<!--end \.entry-->', t, re.S) or [0, ""])[1]
    dl = re.search(r'class="dwnload"\s+href="([^"]+)"', t) or re.search(r'href="([^"]+)"[^>]*class="dwnload"', t)
    img = first_img(re.search(r'full-gallery-thumb">(.*?)</div>', t, re.S).group(1), url) if re.search(r'full-gallery-thumb">(.*?)</div>', t, re.S) else first_img(body, url)
    desc = text_of(re.sub(r"<img[^>]*>", "", body))
    ver = {"winxp": "XP", "win7": "7", "vista": "Vista"}.get(next((c for c in cats if c in ("winxp", "win7", "vista")), ""), None) or version(title) or "7"
    tags = [x for x in re.findall(r'rel="tag">([^<]+)', t.split("Ratings")[0].split("Tags")[-1])][:0]
    e = dict(app=VS, id="desktopthemes-" + m.group(1), title=clean_title(title), date=ym(img or "")[:4],
             tags=[ver, "Visual Styles"], page=url, preview=img, download=html.unescape(dl.group(1)) if dl else None)
    if desc and not BOILER.search(desc):
        e["description"] = desc[:300]
    return e


# ---------------------------------------------------------------- windowsthemesfree.com
DEBUG = [0]
SKINPACK = re.compile(r"how to|tutorial|\bsetup\b|skin\s*pack|skinpack|transformation|wallpaper|cursor|icon\s*pack|start\s*orb", re.I)


def refine_wtf(e):
    """Drop transformation/skin packs; keep only download links that point at a file or an art page."""
    if not e or SKINPACK.search(e["title"] + " " + e["page"]):
        return None
    t = re.sub(r"\s+(for\s+)?(windows\s*\d(\.\d)?\s+)?(theme\s+)?3rd\s*party(\s+theme)?$", "", e["title"], flags=re.I).strip()
    e["title"] = clean_title(t) if t else e["title"]
    dl = e.get("download") or ""
    bad = ("#" in dl or "windowsthemesfree.com" in dl or ("deviantart.com" in dl and not re.search(r"/(art|download)/", dl))
           or re.search(r"skinpacks\.com|/favourites", dl) is not None)
    if bad:
        e["download"] = None
    if len(e.get("date", "")) < 10:
        e["date"] = (e.get("date") or "")[:4]
    if not e.get("date"):
        m = re.search(r"/(20\d\d)/", e["page"])
        e["date"] = m.group(1) if m else ""
    if e["download"] is None and e.get("extra", {}).get("Author") and not re.search(r"/art/", dl):
        pass
    return e


def parse_wtf_old(t, url):
    """2012-2014 captures: whatever WordPress theme the site ran then; keyed on rel=category/tag links."""
    m = re.search(r'id="post-(\d+)"', t)
    cats = [text_of(c) for c in re.findall(r'rel="category tag"[^>]*>(.*?)</a>', t, re.S)] + [text_of(c) for c in re.findall(r'<a [^>]*rel="[^"]*category[^"]*"[^>]*>(.*?)</a>', t, re.S)]
    tags = [text_of(c) for c in re.findall(r'rel="tag"[^>]*>(.*?)</a>', t, re.S)]
    title = (re.search(r'<h[12][^>]*class="[^"]*(?:entry-title|post-title|title)[^"]*"[^>]*>(.*?)</h[12]>', t, re.S) or re.search(r"<title>([^<]*)", t) or [0, ""])[1]
    title = re.sub(r"\s*[-|–»].*Windows Themes Free.*$", "", text_of(title), flags=re.I)
    blob = " ".join(cats + tags + [title]).lower()
    if not re.search(r"visual style|3rd party|msstyles|skin pack", blob) or not title:
        if DEBUG[0] < 3:
            DEBUG[0] += 1
            print("WTF-OLD-SKIP", url, "|", title[:60], "|", cats[:4], tags[:4], "|", len(t), flush=True)
            print("WTF-OLD-HEAD", text_of(t[:6000])[:700], flush=True)
        return None
    d = re.search(r'datetime="(\d{4}-\d\d-\d\d)', t) or re.search(r"/(20\d\d)/(\d\d)/", url)
    d = d.group(1) if d and d.lastindex == 1 else (f"{d.group(1)}-{d.group(2)}" if d else "")
    link = None
    for a in re.finditer(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', t, re.S):
        h, lab = html.unescape(a.group(1)), text_of(a.group(2))
        if re.search(r"windowsthemesfree\.com|facebook|twitter|google|pinterest|linkedin|addthis|feedburner|wordpress", h):
            continue
        if re.search(r"^download|^click here|^get it|^source", lab, re.I) or 'title="Download' in a.group(0) or FILE.search(h) or HOSTS.search(h):
            link = h
            break
    img = re.search(r'<meta property="og:image" content="([^"]+)"', t)
    img = html.unescape(img.group(1)) if img else (re.search(r'src="([^"]*wp-content/uploads/[^"]+)"', t) or [0, None])[1]
    ver = version(title) or version(" ".join(cats)) or "7"
    if img:
        img = re.sub(r"\?.*$", "", html.unescape(img).replace("i0.wp.com/", "")).replace("&#038;", "&")
    e = dict(app=VS, id="wtf-" + (m.group(1) if m else re.sub(r"\W+", "-", urllib.parse.urlparse(url).path.strip("/"))), title=clean_title(title), date=d, tags=[ver, "Visual Styles"], page=url, preview=img, download=link)
    am = re.search(r"//([\w-]+)\.deviantart\.com", link or "")
    if am:
        e["extra"] = {"Author": am.group(1)}
    return refine_wtf(e)


def parse_wtf(text, url):
    t = strip_noise(text)
    m = re.search(r'<section id="post-(\d+)" class="([^"]*)"', t)
    if not m:
        return parse_wtf_old(t, url)
    cls = m.group(2)
    cats = re.findall(r"category-([\w-]+)", cls)
    tagl = re.findall(r"tag-([\w-]+)", cls)
    if not (any("3rd-party" in c or "visual-style" in c for c in cats) or any("visual-style" in x for x in tagl)):
        return None
    title = text_of((re.search(r'<h2 class="entry-title">(.*?)</h2>', t, re.S) or [0, ""])[1])
    d = (re.search(r'class="entry-date published" datetime="(\d{4}-\d\d-\d\d)', t) or [0, ""])[1]
    body = (re.search(r'<div class="entry-content[^"]*">(.*?)<footer|<div class="entry-content[^"]*">(.*)', t, re.S) or [0, "", ""])
    body = body[1] or body[2]
    paras = [text_of(p) for p in re.findall(r"<p>(.*?)</p>", body, re.S)]
    desc = next((p for p in paras if len(p) > 20 and not re.search(r"you can use it with|download|visit|follow|share", p, re.I)), "")
    link = None
    for a in re.finditer(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', body, re.S):
        h, lab = html.unescape(a.group(1)), text_of(a.group(2))
        if re.search(r"windowsthemesfree\.com|facebook|twitter|google|pinterest|linkedin|addthis", h):
            continue
        if re.search(r"^download", lab, re.I) or 'title="Download' in a.group(0) or FILE.search(h) or HOSTS.search(h):
            link = h
            break
    img = re.search(r'<meta property="og:image" content="([^"]+)"', t)
    img = html.unescape(img.group(1)) if img else first_img(body, url)
    if img:
        img = re.sub(r"\?.*$", "", img.replace("i0.wp.com/", ""))
        img = re.sub(r"^//", "https://", img)
    ver = version(" ".join(cats), title)
    ver = {"windows-7-themes": "7"}.get(ver, ver)
    cv = next((v for rx, v in ((r"windows-10", "10"), (r"windows-8-1|windows-8", "8"), (r"windows-7", "7"), (r"windows-xp", "XP"), (r"vista", "Vista")) if any(re.search(rx, c) for c in cats)), None)
    ver = version(title) or cv or ver or "7"
    e = dict(app=kind(body, title), id="wtf-" + m.group(1), title=clean_title(title), date=d, tags=[ver, "Visual Styles"], page=url, preview=img, download=link)
    am = re.search(r"//([\w-]+)\.deviantart\.com", link or "")
    if am:
        e["extra"] = {"Author": am.group(1)}
    if desc:
        e["description"] = desc[:300]
    return refine_wtf(e)


# ---------------------------------------------------------------- 7temas.com
T7_SKIP = re.compile(r"^/(categoria|tag|autor|author|page|wp-[a-z]+|feed|comments|contato|sobre|sitemap|busca|\d{4}/\d\d/?$|\d{4}/?$)", re.I)
T7_NOT = re.compile(r"tutorial|patcher|uxtheme|uxtender|como instalar|como mudar|como criar|dica|download[ -]universal|windowblinds? [\d.]+|programa|software", re.I)


T7_DROP = re.compile(r"tuto|tutorial|\bcomo\b|pol[ií]tica|colocando|n[aã]o-oficiais|irados|mozilla|firefox|melhores|wallpapers?|boot screen|shell32|aquasnap|full hd|costumizando|papel|papéis|contato|sobre|patcher|uxtheme|windowblinds?\s+\d|salvar", re.I)


def refine_t7(e):
    """Only real theme posts: no tutorials, wallpaper dumps or site pages; DT only for .theme/.themepack downloads."""
    if not e or T7_DROP.search(e["title"] + " " + e["page"]):
        return None
    dl = e.get("download") or ""
    if re.search(r"7temas\.com", dl):
        e["download"] = dl = None
    if dl and dl.startswith("/"):
        e["download"] = dl = None
    tl = e["title"].lower()
    ver = "XP" if re.search(r"\bxp\b", tl) else "Vista" if "vista" in tl else None
    if ver:
        e["tags"] = [ver] + e["tags"][1:]
    pack = bool(re.search(r"\.(themepack|deskthemepack|theme)(\?|$)", dl or "", re.I))
    e["app"] = DT if pack else VS
    e["tags"] = [e["tags"][0]] if pack else [e["tags"][0], "Visual Styles"]
    if not e.get("date"):
        m = re.search(r"/(20\d\d)/", e["page"])
        e["date"] = m.group(1) if m else ""
    return e


def parse_temas7(text, url):
    t = strip_noise(text)
    m = re.search(r'<div id="post-(\d+)" class="post">\s*<h1>(.*?)</h1>\s*<ul class="postinfo">(.*?)</ul>', t, re.S)
    if not m:
        return None
    pid, title, info = m.groups()
    title = text_of(title)
    cat = re.search(r'href="[^"]*/categoria/([^"]+?)/?"[^>]*rel="category tag"', info)
    catpath = cat.group(1) if cat else ""
    if "temas" not in catpath or T7_NOT.search(title):
        return None
    dm = re.search(r"(\d{1,2})/(\w+)/(\d{4})", text_of(info))
    d = f"{dm.group(3)}-{PT_MONTH.get(dm.group(2).lower(), 0):02d}-{int(dm.group(1)):02d}" if dm and PT_MONTH.get(dm.group(2).lower()) else ""
    entry = (re.search(r'<div class="entry">(.*?)<div class="clear"></div>\s*</div>|<div class="entry">(.*)', t, re.S) or [0, "", ""])
    entry = entry[1] or entry[2] or ""
    links = [(html.unescape(h), text_of(l)) for h, l in re.findall(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', entry, re.S)]
    dl = next((h for h, l in links if re.search(r"^(download|baixar|baixe)", l, re.I) and not re.search(r"7temas\.com/(categoria|tag)", h)), None)
    if not dl:
        dl = next((h for h, l in links if FILE.search(h) or HOSTS.search(h)), None)
    paras = [text_of(re.sub(r"<img[^>]*>", "", p)) for p in re.findall(r"<p>(.*?)</p>", entry, re.S)]
    desc = next((p for p in paras if len(p) > 25 and p.lower() != title.lower() and not re.search(r"^(download|baixar)|instru", p, re.I)), "")
    ver = version(catpath.replace("-", " ")) or version(title) or "XP"
    if "vista" in catpath:
        ver = "Vista"
    app = kind(text_of(entry), title)
    e = dict(app=app, id="7temas-" + pid, title=clean_title(title), date=d, tags=[ver] + (["Visual Styles"] if app == VS else []), page=url, preview=first_img(entry, url), download=dl)
    if desc:
        e["description"] = desc[:300]
    return refine_t7(e)


SITES = {
    "desktopthemesco": ("desktopthemes.co/*", lambda p: not DT_SKIP.match(p) and re.fullmatch(r"/[\w-]+/?", p or "") and p not in ("", "/"), parse_desktopthemes),
    "windowsthemesfree": ("windowsthemesfree.com/20*", lambda p: re.fullmatch(r"/20\d\d/\d\d/[\w-]+\.html", p) is not None, parse_wtf),
    "temas7": ("7temas.com/20*", lambda p: re.fullmatch(r"/20\d\d/\d\d/[\w-]+/?", p) is not None and not T7_SKIP.match(p), parse_temas7),
}


def archived_downloads(pattern, extra=""):
    """{normalized url: ts} of every capture (any status) under a prefix pattern."""
    q = "https://web.archive.org/cdx/search/cdx?url=" + urllib.parse.quote(pattern, safe="/*:?&=") + "&filter=statuscode:[23]..&collapse=urlkey&fl=timestamp,original&output=json&limit=300000" + extra
    rows = json.loads(fetch(q, timeout=600) or "[]")
    return {norm_url(o): ts for ts, o in rows[1:]}


def resolve_desktopthemes():
    """Second pass over candidates/desktopthemesco.json: keep a download link only when the dead site's file URL has a Wayback capture."""
    path = os.path.join(ROOT, "candidates", "desktopthemesco.json")
    items = json.load(open(path, encoding="utf-8"))
    caps = {}
    for pat, extra in (("desktopthemes.co/*", "&filter=original:.*attachment_id.*"), ("desktopthemes.co/download/*", ""), ("desktopthemes.co/wp-content/uploads/*", "&filter=original:.*(rar|zip|7z|exe)$")):
        caps.update(archived_downloads(pat, extra))
        print("cdx", pat, len(caps), flush=True)
    for e in items:
        e["app"] = VS
        e["tags"] = [e["tags"][0], "Visual Styles"]
        dl = e.get("download")
        ts = caps.get(norm_url(dl)) if dl else None
        if dl and ts:
            e.setdefault("extra", {})["Archive"] = f"https://web.archive.org/web/{ts}/{dl}"
        else:
            e["download"] = None
    items = dedupe(items, "desktopthemesco")
    print("desktopthemesco downloads with a capture:", sum(1 for e in items if e["download"]), "/", len(items), flush=True)
    return finish("desktopthemesco", items, "desktopthemesco.json")


def run(name):
    if name == "desktopthemesco" and os.environ.get("DT_RESOLVE") == "1":
        return resolve_desktopthemes()
    pattern, ok, parse = SITES[name]
    pages = posts(pattern, ok)
    out, seen = [], set()
    for (ts, url), e in crawl(name, pages, lambda t: parse(capture(t[0], t[1]) or "", t[1])):
        if e and e["id"] not in seen:
            seen.add(e["id"])
            out.append(e)
    out = dedupe(sorted(out, key=lambda e: e["id"]), name)
    print(name, "versions:", dict(Counter(e["tags"][0] for e in out)), "apps:", dict(Counter(e["app"] for e in out)),
          "downloads:", sum(1 for e in out if e["download"]), "/", len(out), flush=True)
    return finish(name, out, name + ".json")
