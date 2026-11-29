"""Third-party Windows theme-pack sites (live, >=1 s/request): themes10.win (sitemap + .deskthemepack links) and expothemes.com
(JSON-LD pages; downloads sit behind the site's app, so download is None). Dry run: candidates/windowsthemes3p.json."""
import html, json, os, re, time, urllib.request
from lib import UA
from sources.mswindowsthemes import finish

APP = "Windows Desktop Themes"


def get(url):
    time.sleep(1.1)
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=40).read().decode("utf-8", "replace")
    except Exception as e:
        print("fail", url, e, flush=True)
        return None


def themes10():
    out = []
    idx = get("https://themes10.win/sitemap_index.xml") or ""
    for sm in re.findall(r"<loc>([^<]*post-sitemap\d*\.xml)", idx):
        for u, mod in re.findall(r"<loc>([^<]+)</loc>\s*<lastmod>([^<]+)", get(sm) or ""):
            if u.rstrip("/") == "https://themes10.win":
                continue
            t = get(u) or ""
            f = re.search(r'href="([^"]+\.(?:deskthemepack|themepack|theme))"', t, re.I)
            if not f:
                continue
            ti = html.unescape((re.search(r"<title>([^<]*)", t) or [0, ""])[1])
            ti = re.sub(r"\s*(?:Desktop )?Theme for Windows.*$|\s*[-|].*$", "", ti).strip()
            dp = re.search(r'datePublished":"(\d{4}-\d\d-\d\d)', t)
            sec = re.search(r'article:section" content="([^"]+)"', t)
            og = re.search(r'og:image" content="([^"]+)"', t)
            dl = f.group(1) if f.group(1).startswith("http") else "https://themes10.win" + f.group(1)
            ver = "Windows 10"
            out.append(dict(app=APP, id="themes10-" + re.sub(r"[^a-z0-9]+", "-", u.split("themes10.win/")[-1].lower()).strip("-"), title=ti,
                            date=dp.group(1) if dp else mod[:10], tags=[ver] + ([html.unescape(sec.group(1))] if sec else []), page=u,
                            preview=og.group(1) if og else None, download=dl, extra={}))
    return out


def expothemes():
    out = []
    for u in re.findall(r"<loc>([^<]*/themes/[^<]+)</loc>", get("https://expothemes.com/sitemap_themes.xml") or ""):
        t = get(u) or ""
        m = re.search(r'ld\+json">(\{.*?\})</script>', t, re.S)
        try:
            j = json.loads(m.group(1))
        except Exception:
            continue
        osn = j.get("operatingSystem", "")
        vers = [v for v in ("Windows 7", "Windows 8", "Windows 10", "Windows 11") if v in osn]
        out.append(dict(app=APP, id="expothemes-" + u.rsplit("/", 1)[-1], title=j.get("name", ""), date=(j.get("datePublished") or "")[:10],
                        tags=vers + ([j["keywords"]] if j.get("keywords") else []), page=u, preview=j.get("image"), download=None, extra={}))
    return out


def scrape():
    out, seen = [], set()
    for o in themes10() + expothemes():
        k = (re.sub(r"\W+", "", o["title"].lower()), os.path.basename(o["download"] or ""))
        if k not in seen and o["title"]:
            seen.add(k)
            out.append(o)
    return finish("windowsthemes3p", out, "windowsthemes3p.json")
