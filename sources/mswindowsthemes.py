"""Windows desktop themes rebuilt from Wayback captures (Actions only; dry run writes candidates/<name>.json):
mswindowsthemes = Microsoft's Personalization Gallery (Windows 7/8/10 .themepack/.deskthemepack) and XP-era downloads,
themexp = themexp.org (XP themes and visual styles)."""
import html, json, os, random, re, urllib.parse, urllib.request
from collections import Counter
from lib import UA
from sources.wayback import Blocked, capture, crawl, fetch, cdx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = "Windows Desktop Themes"
LINK = re.compile(r"""(?:href|src)=["']([^"']+\.(?:themepack|deskthemepack|theme|zip|rar|msstyles|exe|msi)(?:\?[^"']*)?)["']""", re.I)
THEMEEXT = re.compile(r"\.(themepack|deskthemepack)(?:\?|$)", re.I)
IMG = re.compile(r"""<img[^>]+src=["']([^"']+)["'][^>]*>""", re.I)
CATS = {"animals", "art", "games", "holiday", "landscapes", "plants", "brands", "nature", "cars", "movies", "tv", "sports", "music", "people", "architecture", "seasons", "scenery", "flowers", "cartoons", "places", "space", "technology", "humor", "food", "travel", "abstract", "fantasy"}


def ts_date(ts):
    return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if ts and len(ts) >= 8 else ""


def human(fname):
    s = urllib.parse.unquote(os.path.splitext(os.path.basename(fname.split("?")[0]))[0])
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s.replace("_", " ").replace("-", " "))
    return re.sub(r"\s+", " ", s).strip()


def unarchive(u):
    return re.sub(r"^(?:https?:)?//web\.archive\.org/web/\d+[a-z_]*/", "", u)


def harvest(text, base, exts=None):
    """[(download_url, title, preview)] for every file link in a page; title/preview from the markup just before it."""
    out, prev_end = [], 0
    for m in LINK.finditer(text):
        href = unarchive(html.unescape(m.group(1)))
        if exts and not re.search(exts, href, re.I):
            prev_end = m.end()
            continue
        win = text[max(prev_end, m.start() - 1500):m.end() + 300]
        prev_end = m.end()
        t = re.findall(r"""(?:alt|title)=["']([^"']{3,100})["']""", win)
        t = [x for x in t if not re.search(r"download|click|image|thumbnail", x, re.I)] or t
        h = re.findall(r"<h\d[^>]*>\s*(?:<a[^>]*>)?\s*([^<]{3,100})", win)
        title = html.unescape((h[-1] if h else t[-1] if t else human(href))).strip()
        im = IMG.findall(win)
        im = [i for i in im if not re.search(r"spacer|pixel|logo|icon|arrow|button", i, re.I)]
        out.append((urllib.parse.urljoin(base, href), title, urllib.parse.urljoin(base, unarchive(im[-1])) if im else None))
    return out


def live(url):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA}), timeout=30)
        return r.status < 400
    except Exception:
        return False


def finish(name, out, path):
    print(name, "per tag:", dict(Counter(t for o in out for t in o["tags"])), "years:", dict(sorted(Counter(o["date"][:4] for o in out).items())), flush=True)
    for o in random.sample(out, min(40, len(out))):
        print("SAMPLE", o["tags"], "|", o["title"][:50], "|", o["date"], "|", o["page"], "|", o["preview"], "|", o["download"], flush=True)
    if os.environ.get("WT_PUBLISH") != "1":
        os.makedirs(os.path.join(ROOT, "candidates"), exist_ok=True)
        with open(os.path.join(ROOT, "candidates", path), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, ensure_ascii=False, sort_keys=True)
        print(f"dry run: {len(out)} candidates written to candidates/{path} (not published)", flush=True)
        return []
    return out


def pages(patterns):
    rows = {}
    for p in patterns:
        for ts, orig in cdx(p, "&limit=100000"):
            rows.setdefault(orig, ts)
        print("cdx", p, len(rows), flush=True)
    return sorted(rows.items())


def category(orig, text):
    s = urllib.parse.unquote(orig).lower() + " " + (re.search(r"<title>([^<]*)", text) or [0, ""])[1].lower()
    found = [c.title() for c in sorted(CATS) if re.search(rf"\b{c}\b", s)]
    return found[:1]


def scrape():
    # Windows 7/8/10 gallery; en-US only (other locales repeat the same download.microsoft.com files)
    pats = ["windows.microsoft.com/en-US/windows/themes*", "windows.microsoft.com/en-US/windows/downloads/themes*",
            "windows.microsoft.com/en-US/windows/personalize*", "windows.microsoft.com/en-US/windows7/themes*",
            "windows.microsoft.com/en-US/windows-8/themes*", "windows.microsoft.com/en-US/windows-8/desktop-themes*",
            "windows.microsoft.com/en-US/windows-10/desktop-themes*", "support.microsoft.com/en-us/windows/desktop-themes*",
            "support.microsoft.com/en-us/help/*themes*", "support.microsoft.com/en-us/windows/themes*",
            "microsoft.com/en-us/windows/themes*", "microsoft.com/en-us/windows/desktop-themes*"]
    xp = ["microsoft.com/windowsxp/downloads/desktop/*", "microsoft.com/windowsxp/evaluation/features/pluspack*"]
    DEBUG = int(os.environ.get("WT_DEBUG", "3"))
    items = {}

    def page(t):
        orig, ts = t
        text = capture(ts, orig) or ""
        return ts, text

    for kind, plist in (("gallery", pats), ("xp", xp)):
        for (orig, ts0), (ts, text) in crawl("mswt " + kind, pages(plist), lambda t: page(t)):
            exts = r"\.(themepack|deskthemepack)" if kind == "gallery" else r"\.(themepack|theme|zip|exe|msi)"
            if "/wallpaper/" in orig.lower() or orig.lower().endswith("default.mspx") or "sysreqs" in orig.lower():
                continue
            for dl, title, prev in harvest(text, orig, exts):
                if kind == "xp" and not re.search(r"theme|plus|wallpaper|desktop|skin|bliss|energy|royale|zune|embedded", dl + " " + title + " " + orig, re.I):
                    continue
                if kind == "gallery" and "download.microsoft.com" not in dl and "microsoft.com" not in dl:
                    continue
                k = (title.lower(), os.path.basename(dl.split("?")[0]).lower())
                e = items.get(k)
                if e:
                    e["ts"] = min(e["ts"], ts)
                    e["cat"] = e["cat"] or category(orig, text)
                    e["preview"] = e["preview"] or prev
                else:
                    if kind == "xp":
                        title = (re.search(r"<title>\s*([^<|]{3,100})", text) or [0, title])[1].strip() if len(harvest(text, orig, exts)) == 1 else title
                    items[k] = dict(title=title, dl=dl, preview=prev, page=orig, ts=ts, cat=category(orig, text), kind=kind)
                    if DEBUG and len(items) <= DEBUG:
                        print("DEBUG item", items[k], flush=True)
    # first capture of each download file
    firsts = {}
    for p in ("download.microsoft.com/download/*", ):
        try:
            for ts, orig in cdx(p, "&limit=200000&filter=original:.*\\.(themepack|deskthemepack|theme)"):
                firsts.setdefault(unarchive(orig).lower(), ts)
        except Exception as e:  # noqa
            print("download cdx failed:", e, flush=True)
    try:
        for ts, orig in cdx("download.microsoft.com/download/whistler/*", "&limit=100000"):
            o = unarchive(orig)
            if re.search(r"theme|scrnsvr|ssaver|screensav|skin|plus|bliss|zune|embedded", o, re.I) and re.search(r"\.(exe|zip|msi)$", o, re.I) and not any(e["dl"].lower().split(":80")[0] == o.lower().split(":80")[0] for e in items.values()):
                items[("whistler", o.lower())] = dict(title=human(o), dl=o, preview=None, page=o, ts=ts, cat=[], kind="xp")
    except Exception as e:  # noqa
        print("whistler cdx failed:", e, flush=True)
    out = []
    for k, e in sorted(items.items()):
        dl = e["dl"]
        dt = ts_date(min(e["ts"], firsts.get(dl.lower(), e["ts"])))
        if e["kind"] == "xp":
            ver, tags = "Windows XP", ["Windows XP"]
        elif dl.lower().split("?")[0].endswith("deskthemepack"):
            ver = "Windows 10" if "support.microsoft.com" in e["page"] or e["ts"] >= "20150729" else "Windows 8"
            tags = [ver]
        else:
            tags = ["Windows 7"]
        app = APP
        if e["kind"] == "xp":
            lo = (dl + " " + e["page"]).lower()
            app = "Screensavers" if re.search(r"scrnsvr|ssaver|screensav", lo) else "Windows Media Player" if re.search(r"skin", lo) else APP
        out.append(dict(app=app, id="mstheme-" + re.sub(r"[^a-z0-9]+", "-", os.path.splitext(os.path.basename(dl.split("?")[0]))[0].lower()).strip("-"),
                        title=e["title"], date=dt, tags=tags + e["cat"], page=e["page"], preview=e["preview"], download=dl,
                        extra=dict(Author="Microsoft", **({"Archive": f"https://web.archive.org/web/{firsts[dl.lower()]}/{dl}"} if dl.lower() in firsts else {}))))
    if os.environ.get("GITHUB_ACTIONS"):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(4) as ex:
            for o, ok in zip(out, ex.map(lambda o: live(o["download"]), out)):
                o["extra"]["Download"] = "live" if ok else "dead"
        print("download liveness:", Counter(o["extra"]["Download"] for o in out), flush=True)
    return finish("mswindowsthemes", out, "mswindowsthemes.json")


if __name__ == "__main__":
    t = '<div><img src="/img/a_thumb.jpg"><h3><a href="x">Sunny Beaches</a></h3><a href="http://download.microsoft.com/download/1/2/Beaches.themepack">dl</a></div>'
    assert harvest(t, "http://windows.microsoft.com/en-US/windows/themes", r"\.themepack") == [("http://download.microsoft.com/download/1/2/Beaches.themepack", "Sunny Beaches", "http://windows.microsoft.com/img/a_thumb.jpg")], harvest(t, "http://windows.microsoft.com/en-US/windows/themes")
    assert human("Sunny_BeachesUS.themepack") == "Sunny Beaches US"
    print("ok")
