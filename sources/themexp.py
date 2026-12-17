"""themexp.org (Windows XP themes, visual styles, boot/logon screens; dead), rebuilt from Wayback preview.php?mid=N captures.
Actions only. With no data/themexp.json yet, a dry run writes candidates/themexp.json. Once data/themexp.json exists, a run resumes:
it keeps the published items, fetches only the pages they don't cover (the first crawl hit its time budget about halfway), and
returns old + new, so reruns are safe and each one adds what fits in its time budget."""
import html, os, re, urllib.parse
from collections import Counter
from lib import load
from sources.wayback import capture, crawl, cdx
from sources.mswindowsthemes import finish, human, ts_date, unarchive

TYPES = {"vs": ("Windows Visual Styles", "Windows XP", "Visual Styles"), "boot": ("Windows Boot Screens", "Windows XP", "Boot Screens"),
         "logon": ("Windows Logon Screens", "Windows XP", "Logon Screens"), "themes": ("Windows Desktop Themes", "Windows XP", "Themes"),
         "theme": ("Windows Desktop Themes", "Windows XP", "Themes"), "xp": ("Windows Desktop Themes", "Windows XP", "Themes"),
         "win7": ("Windows Desktop Themes", "Windows 7", "Themes"), "login": ("Windows Logon Screens", "Windows XP", "Logon Screens"),
         "icon": ("Windows Icons", "Windows XP", "Icons"), "icons": ("Windows Icons", "Windows XP", "Icons"),
         "cursor": ("Cursors", "Windows XP", "Cursors"), "cursors": ("Cursors", "Windows XP", "Cursors"),
         "wb": ("WindowBlinds", "Windows XP", "WindowBlinds"), "ebi": ("Windows Visual Styles", "Windows XP", "ExplorerBar"), "vista": ("Windows Desktop Themes", "Windows Vista", "Themes")}
SKIP = {"wp"}
FIRST = ("vista", "win7", "themes", "theme", "xp", "wb")  # sections the first crawl never reached; fetch these before the rest


def order(jobs, have):
    """Jobs whose mid isn't already published, the sections in FIRST before the rest."""
    return sorted((j for j in jobs if f"themexp-{j[0]}" not in have), key=lambda j: (j[1][3] not in FIRST, j[0]))
SUFFIX = re.compile(r"\s*(?:(?:Windows 7 Themes?|Vista Themes?|Cursor Sets?|Window Blinds|ExplorerBar Icons?|Logins?|Visual Styles?|Wallpapers?|Boot Screens?|Logon Screens?|Themes?|Icons?|Cursors?|Screensavers?|Win7|Windows 7)\s+)?Download Page.*$", re.I)
FS = re.compile(r"""https?://(?:www\.)?filesubmit\.com/dl\.php\?[^"'<>\s]+""", re.I)
TXDL = re.compile(r"""(?:href=["'])((?:https?://(?:www\.)?themexp\.org)?/?download[^"'<>\s]*)""", re.I)


def mid_type(u):
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
    return (q.get("mid") or [None])[0], (q.get("type") or [""])[0].lower()


def clean(t):
    t = SUFFIX.sub("", re.sub(r"\s*themexp\.org\s*$", "", html.unescape(t), flags=re.I)).strip()
    t = re.sub(r"\s*\(\d+\)\s*$", "", t)
    t = re.sub(r"\s*(?:XP\s+)?(?:Windows 7 Themes?|Vista Themes?|Cursor Sets?|Window Blinds|ExplorerBar Icons?|Logins?|Themes?|Visual Styles?|Boot Screens?|Logon Screens?|Login Screens?|Icons?|Cursors?|WindowBlinds|Wallpapers?)(?:\s*/\s*(?:Themes?|Visual Styles?|Icons?))*\s*Preview\s*$", "", t, flags=re.I)
    t = re.sub(r"^ThemeXP\s*-\s*(?:Preview)?\s*$", "", t, flags=re.I)
    return re.sub(r"\s+XP$", "", re.sub(r"\s+", " ", t.strip()), flags=re.I).strip()


def name_param(u):
    n = (urllib.parse.parse_qs(urllib.parse.urlsplit(u).query).get("name") or [""])[0]
    return clean(re.sub(r"\.(zip|rar|exe|msstyles|theme)$", "", n.replace("+", " ").replace("_", " "), flags=re.I))


def infer_type(text):
    m = re.search(r"theme_detail&(?:amp;)?type=(\w+)", text)
    if m:
        return m.group(1).lower()
    m = re.search(r"screenshots/(?:large|small)/(\w+)/", text)
    return m.group(1).lower() if m else ""


def parse(text, orig):
    t = html.unescape((re.search(r"<title>\s*([^<]*)", text) or [0, ""])[1]).strip()
    h = re.search(r"<h[12][^>]*>\s*(?:<[^>]+>\s*)*([^<]{3,100})", text)
    tc = re.search(r"theme_detail&(?:amp;)?type=\w+&(?:amp;)?name=([^&\"']+)", text)
    title = name_param(orig) or (name_param("?name=" + tc.group(1)) if tc else "") or clean(t) or (clean(h.group(1)) if h else "")
    fs = FS.search(text) or re.search(r"""https?://(?:www\.)?themexp\.org/(?:download|dl)[^"'<>\s]*""", text, re.I)
    tx = TXDL.search(text)
    au = re.search(r"(?:Author|Created by|Submitted by)\s*:?\s*(?:<[^>]+>\s*)*([A-Za-z0-9_.\- ]{2,40})<", text, re.I)
    dlf = re.search(r"""dlfile\.php\?[^"'<>\s]+""", text)
    mid = (re.search(r"mid=(\d+)", orig) or [0, ""])[1]
    if not fs and dlf:
        fs = re.match("(.*)", "http://themexp.org/" + html.unescape(dlf.group(0)))
    if not fs:
        f2 = re.search(r"""href=["']([^"']*(?:download\.php|dl\.php|getfile)[^"']*)["']""", text, re.I)
        fs = f2 and re.match("(.*)", urllib.parse.urljoin("http://themexp.org/", html.unescape(f2.group(1))))
    return dict(title=title, raw=t, typ=infer_type(text), fs=html.unescape(fs.group(0)) if fs else None,
                tx=urllib.parse.urljoin("http://themexp.org/", html.unescape(tx.group(1))) if tx else None, author=au.group(1).strip() if au else "")


def scrape():
    best = {}
    for host in ("themexp.org", "www.themexp.org"):
        for ts, orig in cdx(f"{host}/preview.php*", "&limit=300000"):
            mid, typ = mid_type(unarchive(orig))
            if not mid or not mid.isdigit():
                continue
            cur = best.get(mid)
            plain = "view=" not in orig  # prefer the bare capture; otherwise earliest
            if not cur or (plain and not cur[2]) or (plain == cur[2] and ts < cur[0]):
                best[mid] = (ts, orig, plain, typ)
    print("themexp mids:", len(best), "by type:", dict(Counter(v[3] for v in best.values())), flush=True)
    dump = Counter()
    for mid, v in sorted(best.items()):
        if dump[v[3]] < 3 and v[3] not in SKIP:
            dump[v[3]] += 1
            tx = capture(v[0], v[1]) or ""
            print("DUMP", repr(v[3]), mid, v[1], "| title:", re.search(r"<title>([^<]*)", tx) and re.search(r"<title>([^<]*)", tx).group(1).strip(), "| links:",
                  [h for h in re.findall(r"""(?:href|src)=["']([^"']+)["']""", tx) if re.search(r"download|dl\.|filesubmit|\.zip|\.rar|\.exe|screenshots", h, re.I)][:8], flush=True)
    old = load("themexp.json") or []
    have = {o["id"] for o in old}
    jobs = order(((m, v) for m, v in best.items() if v[3] not in SKIP), have)
    print("themexp: already have", len(have), "items; resuming with", len(jobs), "pages, by type:", dict(Counter(v[3] for _, v in jobs)), flush=True)
    done = crawl("themexp", jobs, lambda j: parse(capture(j[1][0], j[1][1]) or "", j[1][1]))
    out, seen, bad = [], set(), Counter()
    for (mid, (ts, orig, _, typ)), r in done:
        if not r or not r["title"] or re.search(r"listings|search page", r["raw"], re.I):
            bad["not an item"] += 1
            continue
        typ = typ or r["typ"]
        m = TYPES.get(typ)
        if typ in SKIP:
            continue
        if not m:
            bad["unmapped type " + typ] += 1
            continue
        app, ver, tag = m
        if ver == "Windows XP" and re.search(r"\b(win(dows)?\s?7)\b", r["title"], re.I):
            ver = "Windows 7"
        key = (r["title"].lower(), mid)
        if key in seen:
            continue
        seen.add(key)
        # a guessed dlfile.php link isn't a capture; the published data keeps only download links the page itself had
        dl = r["fs"] if old else (r["fs"] or f"http://themexp.org/dlfile.php?www.themexp.org+themexp+{mid}.zip")
        extra = {k: v for k, v in dict(Author=r["author"], Mirror=f"http://www.filesubmit.com/dl.php?www.themexp.org+themexp+{mid}.zip").items() if v}
        out.append(dict(app=app, id=f"themexp-{mid}", title=r["title"], date=ts_date(ts), tags=[ver, tag], page=unarchive(orig).replace("http://www.", "http://"),
                        preview=f"http://themexp.org/screenshots/large/{typ}/{mid}.jpg", download=dl, extra=extra))
    print("themexp skipped:", dict(bad), "per app:", dict(Counter(o["app"] for o in out)), "per type tag:", dict(Counter(o["tags"][1] for o in out)),
          "with download:", sum(1 for o in out if o["download"]), flush=True)
    if not old:
        return finish("themexp", out, "themexp.json")
    out = [o for o in out if o["id"] not in have]
    print("themexp: adding", len(out), "new items, per app:", dict(Counter(o["app"] for o in out)), flush=True)
    return old + out


if __name__ == "__main__":
    p = parse("<title>Apple Visual Styles  Download Page themexp.org</title><a href=\"http://www.filesubmit.com/dl.php?www.themexp.org+themexp+180498.zip\">x</a>", "")
    assert p["title"] == "Apple" and p["fs"].endswith("180498.zip"), p
    assert parse("<title>FBI MATRIX Wallpaper  Download Page themexp.org</title>", "")["title"] == "FBI MATRIX"
    assert mid_type("http://themexp.org/preview.php?mid=5&type=vs&view=date") == ("5", "vs")
    jobs = [("100", (0, "", True, "login")), ("200", (0, "", True, "win7")), ("300", (0, "", True, "vista")), ("400", (0, "", True, "boot"))]
    assert [m for m, _ in order(jobs, {"themexp-400"})] == ["200", "300", "100"]
    print("ok")
