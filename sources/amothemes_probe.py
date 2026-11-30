"""Probe: dumps raw AMO theme listing/detail captures to candidates/probe/ for parser development. Not published."""
import json, os, re
from sources.wayback import capture, fetch
from sources.amothemes import ROOT, cdx_all, cdx_hit, DETAIL


def scrape():
    out = os.path.join(ROOT, "candidates", "probe")
    os.makedirs(out, exist_ok=True)
    def dump(name, text):
        open(os.path.join(out, name), "w", encoding="utf-8").write(text or "")
    pick = []
    for pat, years in (("addons.mozilla.org/en-US/firefox/complete-themes/*", ("2012", "2014", "2017")), ("addons.mozilla.org/en-US/firefox/browse/type:2*", ("2008", "2009", "2010")),
                       ("addons.mozilla.org/en-US/thunderbird/themes/*", ("2017",)), ("addons.mozilla.org/en-US/seamonkey/themes/*", ("2017",))):
        rows = cdx_all(pat, pages=1)
        print("probe", pat, len(rows), flush=True)
        for y in years:
            r = [x for x in rows if x[0].startswith(y)]
            r.sort(key=lambda x: len(x[1]))
            for ts, o in r[:1]:
                pick.append((ts, o))
    slugs = {}
    for i, (ts, o) in enumerate(pick):
        t = capture(ts, o)
        dump(f"list{i}.html", f"<!-- {ts} {o} -->\n" + (t or ""))
        print("probe listing", i, ts, o, len(t or ""), flush=True)
        for m in list(DETAIL.finditer((t or "").replace("&amp;", "&")))[:60]:
            slugs.setdefault(m.group(2), (m.group(0), ts))
    print("probe slugs", len(slugs), list(slugs)[:40], flush=True)
    for j, (s, (u, ts)) in enumerate(list(slugs.items())[:14]):
        url = f"https://addons.mozilla.org/en-US/firefox/addon/{s}/"
        t = fetch(f"https://web.archive.org/web/{ts}id_/{url}")
        dump(f"detail{j}_{s[:30]}.html", f"<!-- {ts} {url} -->\n" + (t or ""))
        print("probe detail", s, len(t or ""), flush=True)
    for pat in ("releases.mozilla.org/pub/mozilla.org/addons/*", "addons.cdn.mozilla.net/user-media/addons/2*"):
        r = cdx_all(pat, pages=1, size=20)
        print("probe files", pat, r[:10], flush=True)
    return []
