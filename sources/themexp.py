"""themexp.org (Windows XP themes, visual styles, boot/logon screens; dead), rebuilt from Wayback preview.php?mid=N captures.
Actions only; dry run writes candidates/themexp.json."""
import html, os, re, urllib.parse
from collections import Counter
from sources.wayback import capture, crawl, cdx
from sources.mswindowsthemes import finish, human, ts_date, unarchive

TYPES = {"vs": ("Windows Visual Styles", "Windows XP", "Visual Styles"), "boot": ("Windows Boot Screens", "Windows XP", "Boot Screens"),
         "logon": ("Windows Logon Screens", "Windows XP", "Logon Screens"), "themes": ("Windows Desktop Themes", "Windows XP", "Themes"),
         "theme": ("Windows Desktop Themes", "Windows XP", "Themes"), "xp": ("Windows Desktop Themes", "Windows XP", "Themes"),
         "win7": ("Windows Desktop Themes", "Windows 7", "Themes")}
SKIP = {"wp"}
SUFFIX = re.compile(r"\s*(?:(?:Visual Styles?|Wallpapers?|Boot Screens?|Logon Screens?|Themes?|Icons?|Cursors?|Screensavers?|Win7|Windows 7)\s+)?Download Page.*$", re.I)
FS = re.compile(r"""https?://(?:www\.)?filesubmit\.com/dl\.php\?[^"'<>\s]+""", re.I)
TXDL = re.compile(r"""(?:href=["'])((?:https?://(?:www\.)?themexp\.org)?/?download[^"'<>\s]*)""", re.I)


def mid_type(u):
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
    return (q.get("mid") or [None])[0], (q.get("type") or [""])[0].lower()


def parse(text, orig):
    t = html.unescape((re.search(r"<title>\s*([^<]*)", text) or [0, ""])[1]).strip()
    title = SUFFIX.sub("", re.sub(r"\s*themexp\.org\s*$", "", t, flags=re.I)).strip()
    fs = FS.search(text)
    tx = TXDL.search(text)
    au = re.search(r"(?:Author|Created by|Submitted by)\s*:?\s*(?:<[^>]+>\s*)*([A-Za-z0-9_.\- ]{2,40})<", text, re.I)
    return dict(title=title, raw=t, fs=html.unescape(fs.group(0)) if fs else None,
                tx=urllib.parse.urljoin("http://themexp.org/", html.unescape(tx.group(1))) if tx else None, author=au.group(1).strip() if au else "")


def scrape():
    best = {}
    for host in ("themexp.org", "www.themexp.org"):
        for ts, orig in cdx(f"{host}/preview.php*", "&limit=300000"):
            mid, typ = mid_type(unarchive(orig))
            if not mid:
                continue
            cur = best.get(mid)
            plain = "view=" not in orig  # prefer the bare capture; otherwise earliest
            if not cur or (plain and not cur[2]) or (plain == cur[2] and ts < cur[0]):
                best[mid] = (ts, orig, plain, typ)
    print("themexp mids:", len(best), "by type:", dict(Counter(v[3] for v in best.values())), flush=True)
    jobs = sorted((m, v) for m, v in best.items() if v[3] not in SKIP)
    done = crawl("themexp", jobs, lambda j: parse(capture(j[1][0], j[1][1]) or "", j[1][1]))
    out, seen, bad = [], set(), Counter()
    for (mid, (ts, orig, _, typ)), r in done:
        if not r or not r["title"] or re.search(r"listings|search page", r["raw"], re.I):
            bad["not an item"] += 1
            continue
        m = TYPES.get(typ)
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
        dl = r["fs"] or r["tx"]
        extra = {k: v for k, v in dict(Author=r["author"], Mirror=r["tx"] if r["fs"] else None).items() if v}
        out.append(dict(app=app, id=f"themexp-{mid}", title=r["title"], date=ts_date(ts), tags=[ver, tag], page=unarchive(orig).replace("http://www.", "http://"),
                        preview=f"http://themexp.org/screenshots/large/{typ}/{mid}.jpg", download=dl, extra=extra))
    print("themexp skipped:", dict(bad), "per app:", dict(Counter(o["app"] for o in out)), "per type tag:", dict(Counter(o["tags"][1] for o in out)),
          "with download:", sum(1 for o in out if o["download"]), flush=True)
    return finish("themexp", out, "themexp.json")


if __name__ == "__main__":
    p = parse("<title>Apple Visual Styles  Download Page themexp.org</title><a href=\"http://www.filesubmit.com/dl.php?www.themexp.org+themexp+180498.zip\">x</a>", "")
    assert p["title"] == "Apple" and p["fs"].endswith("180498.zip"), p
    assert parse("<title>FBI MATRIX Wallpaper  Download Page themexp.org</title>", "")["title"] == "FBI MATRIX"
    assert mid_type("http://themexp.org/preview.php?mid=5&type=vs&view=date") == ("5", "vs")
    print("ok")
