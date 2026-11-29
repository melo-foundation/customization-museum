import hashlib, html, json, os, random, re, subprocess, time
from collections import Counter
from lib import CACHE, ROOT, UA, pmap

BASE = "https://www.wincustomize.com"
# 0 = full crawl (hours); WINCUSTOMIZE_PAGES=5 for a sample
MAX_PAGES = int(os.environ.get("WINCUSTOMIZE_PAGES", "0"))
# stop fetching new pages after this many seconds; the page cache lets the next run resume
BUDGET = float(os.environ.get("WINCUSTOMIZE_BUDGET", str(4.5 * 3600)))
START = time.time()

APPS = {
    "windowblinds": "WindowBlinds", "windowblinds_textures": "WindowBlinds",
    "desktopx_objects": "DesktopX", "desktopx_themes": "DesktopX", "desktopx_widgets": "DesktopX",
    "iconpackager": "IconPackager", "cursorfx": "CursorFX", "logonstudio": "Windows Logon Screens", "logonstudio_xp": "Windows Logon Screens",
    "bootskins": "Windows Boot Screens", "bootskins_xp": "Windows Boot Screens", "objectdock": "ObjectDock", "objectdock_backgrounds": "ObjectDock",
    "objectbar2": "ObjectBar", "rainmeter": "Rainmeter", "rainlendar": "Rainlendar", "sysmetrix": "SysMetrix",
    "winmedia": "Windows Media Player", "winstep": "Winstep", "xion": "XION",
    "maxthon": "Maxthon", "shadowfx": "ShadowFX", "curtains": "Curtains", "start10_menus": "Start10",
    "start11_pages": "Start11", "start_menu_buttons": "Start menu buttons", "sound_schemes": "Sound schemes",
    "desktop_gadgets": "Gadgets", "sidebar_gadgets": "Gadgets", "google_gadgets": "Gadgets",
    "icons": "Icons", "dream": "DeskScapes", "screensavers": "Screensavers", "rightclick": "RightClick",
    "suites": "Suites", "tiles": "Tiles",
}
# winamp (classic skins) is excluded; the listing cannot tell .wal modern skins apart
# wallpapers/screenshots/premium/game mods aren't program customizations
# DeskScapes ("dream") is backlogged; WINCUSTOMIZE_DREAM=1 includes it
CATS = [c for c in APPS if c != "dream" or os.environ.get("WINCUSTOMIZE_DREAM") == "1"]


TAGS = {"logonstudio": "LogonStudio", "logonstudio_xp": "LogonStudio", "bootskins": "BootSkin", "bootskins_xp": "BootSkin"}


class OutOfTime(Exception):
    pass


def get(url):
    """Cloudflare here challenges Python's urllib but not curl, so fetch with curl into lib's cache."""
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest())
    if os.path.exists(path):
        return open(path, encoding="utf-8").read()
    if time.time() - START > BUDGET:
        raise OutOfTime(url)
    time.sleep(1)
    for attempt in range(3):
        r = subprocess.run(["curl", "-sL", "-m", "60", "-A", UA, "-w", "\n%{http_code}", url], capture_output=True, text=True, errors="replace")
        body, _, code = r.stdout.rpartition("\n")
        if code == "200" and "<title>Just a moment" not in body:
            os.makedirs(CACHE, exist_ok=True)
            open(path, "w", encoding="utf-8").write(body)
            return body
        if code == "404":
            return None
        time.sleep(5 * 2 ** attempt)
    raise RuntimeError(f"failed: {url}")


CARD = re.compile(
    r'<div class="explore_listing[^"]*">.*?<a href="/explore/([a-z0-9_]+)/(\d+)/">\s*<img src="([^"]+)"[^>]*alt="([^"]*)"'
    r'.*?<a href="/explore/[a-z0-9_]+">([^<]+)</a>.*?<h2>\s*By <a href="[^"]*">([^<]*)</a>.*?Updated (\d+)/(\d+)/(\d+)',
    re.S,
)


def last_page(cat):
    text = get(f"{BASE}/explore/{cat}") or ""
    pages = [int(p) for p in re.findall(rf'href="/explore/{cat}/page/(\d+)"', text)]
    return max(pages, default=1)


def page_url(cat, n):
    return f"{BASE}/explore/{cat}" + (f"/page/{n}" if n > 1 else "")


def parse(text):
    for cat, iid, img, title, label, author, m, d, y in CARD.findall(text or ""):
        yield dict(
            app=APPS.get(cat, label.strip()), id=f"wincustomize-{cat}-{iid}", title=html.unescape(title),
            date=f"{y}-{int(m):02d}-{int(d):02d}", page=f"{BASE}/explore/{cat}/{iid}/",
            preview=html.unescape(img).split("?")[0], download=f"{BASE}/explore/{cat}/{iid}/download",
            tags=sorted({html.unescape(label.strip()), TAGS.get(cat, html.unescape(label.strip()))}),
            extra={"Author": html.unescape(author).strip()} if author.strip() else {}, description="",
        )


def safe_get(url):
    try:
        return get(url)
    except OutOfTime:
        return None
    except RuntimeError as e:
        print("skip", e, flush=True)
        return None


def scrape():
    jobs = []
    for cat in CATS:
        try:
            n = last_page(cat) if not MAX_PAGES else min(last_page(cat), MAX_PAGES)
        except (OutOfTime, RuntimeError):
            continue
        jobs += [(cat, i) for i in range(1, n + 1)]
    print(f"wincustomize: {len(jobs)} listing pages", flush=True)
    items, done, left = {}, 0, 0

    def one(job):
        return job, safe_get(page_url(*job))

    for job, text in pmap(one, jobs, workers=3):
        if text is None:
            left += 1
            continue
        done += 1
        for e in parse(text):
            items[e["id"]] = e
    print(f"wincustomize: {done}/{len(jobs)} pages, {left} still to fetch ({'complete' if not left else 'rerun to resume'})", flush=True)
    out = sorted(items.values(), key=lambda x: x["date"], reverse=True)
    for o in random.sample(out, min(40, len(out))):
        print("SAMPLE", o["app"], "|", o["title"][:60], "|", o["page"], flush=True)
    print("per app:", dict(Counter(o["app"] for o in out)), flush=True)
    if os.environ.get("WC_PUBLISH") != "1":
        os.makedirs(os.path.join(ROOT, "candidates"), exist_ok=True)
        with open(os.path.join(ROOT, "candidates", "wincustomize.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, ensure_ascii=False, sort_keys=True)
        print(f"dry run: {len(out)} candidates written to candidates/wincustomize.json (not published)", flush=True)
        return []
    return out
