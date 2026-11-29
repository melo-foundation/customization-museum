"""themexp.org (Windows XP themes and visual styles, dead), rebuilt from Wayback captures. Actions only; dry run."""
import html, os, re, urllib.parse
from sources.wayback import capture, crawl, cdx
from sources.mswindowsthemes import finish, harvest, human, ts_date, unarchive

HOSTS = ("themexp.org", "www.themexp.org")
STYLE = re.compile(r"visual\s*style|msstyles|\bskins?\b", re.I)


def parse(text, orig):
    title = (re.search(r"<h1[^>]*>\s*(?:<[^>]+>)*([^<]{3,120})", text) or re.search(r"<title>([^<]{3,120})", text) or [0, ""])[1]
    title = re.sub(r"\s*[-|:]\s*(?:Theme)?XP.*$", "", html.unescape(title)).strip()
    files = [f for f in harvest(text, orig, r"\.(zip|rar|msstyles|theme|exe)") if not re.search(r"banner|ad[s_]", f[0], re.I)]
    return title, files, text


def scrape():
    rows = {}
    for host in HOSTS:
        for pat in (f"{host}/*",):
            for ts, orig in cdx(pat, "&limit=200000"):
                rows.setdefault(unarchive(orig).split("#")[0], (ts, orig))
    # content pages carry a file or an id in the query/path; drop site chrome
    rows = {u: v for u, v in rows.items() if re.search(r"id=\d+|/(?:skins?|themes?|download|visual)[^/]*/[^/]+|\.(?:zip|rar)$", u, re.I) and not re.search(r"\.(?:css|js|png|jpe?g|gif|ico)$", u, re.I)}
    print("themexp pages:", len(rows), flush=True)
    done = crawl("themexp", sorted(rows.items()), lambda t: parse(capture(t[1][0], t[1][1]) or "", t[1][1]))
    out, seen = [], set()
    for (u, (ts, orig)), r in done:
        if not r:
            continue
        title, files, text = r
        for dl, t2, prev in files[:1]:
            key = (title.lower(), os.path.basename(dl.lower()))
            if key in seen or not title:
                continue
            seen.add(key)
            style = bool(STYLE.search(u + " " + title + " " + dl)) or dl.lower().endswith(".msstyles")
            app = "Windows Visual Styles" if style else "Windows Desktop Themes"
            au = re.search(r"(?:author|by|creator)\s*:?\s*(?:<[^>]+>\s*)*([A-Za-z0-9_.\- ]{2,40})<", text, re.I)
            out.append(dict(app=app, id="themexp-" + re.sub(r"[^a-z0-9]+", "-", u.lower().split("themexp.org")[-1]).strip("-")[:80], title=title,
                            date=ts_date(ts), tags=["Windows XP"], page=orig, preview=prev, download=dl,
                            extra={"Author": html.unescape(au.group(1)).strip()} if au else {}))
    return finish("themexp", out, "themexp.json")
