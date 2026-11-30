"""Probe: counts CDX families and dumps old-era AMO pages to candidates/probe2/. Not published."""
import os, re
from sources.wayback import capture, fetch
from sources.amothemes import ROOT, cdx_all


def scrape():
    out = os.path.join(ROOT, "candidates", "probe2")
    os.makedirs(out, exist_ok=True)
    allrows = {}
    for pat in ("addons.mozilla.org/en-US/thunderbird/browse/*", "addons.mozilla.org/en-US/seamonkey/browse/*", "addons.mozilla.org/en-US/thunderbird/complete-themes/*",
                "addons.mozilla.org/en-US/seamonkey/complete-themes/*", "addons.mozilla.org/en-US/mozilla/browse/*", "addons.mozilla.org/en-US/firefox/browse/*",
                "addons.mozilla.org/thunderbird/*", "addons.mozilla.org/seamonkey/*", "addons.mozilla.org/en-US/firefox/addon/1*", "addons.mozilla.org/en-US/firefox/addon/12533*",
                "addons.mozilla.org/en-US/firefox/addon/6174*", "addons.mozilla.org/en-US/firefox/themes/*", "addons.mozilla.org/themes/*", "addons.mozilla.org/en-US/firefox/extensions/themes*",
                "addons.mozilla.org/en-US/firefox/personas/*"):
        try:
            r = cdx_all(pat, pages=1, size=3000)
        except Exception as e:
            r = []
            print("probe fail", pat, e, flush=True)
        allrows[pat] = r
        print("probe", pat, len(r), [o for _, o in r[:6]], flush=True)
    for i, (ts, o) in enumerate(allrows["addons.mozilla.org/en-US/firefox/addon/12533*"][:2] + allrows["addons.mozilla.org/en-US/firefox/addon/6174*"][:2]):
        t = capture(ts, o)
        open(os.path.join(out, f"old{i}.html"), "w", encoding="utf-8").write(f"<!-- {ts} {o} -->\n" + (t or ""))
        print("probe old", i, ts, o, len(t or ""), flush=True)
    for pat in ("addons.mozilla.org/en-US/thunderbird/browse/*", "addons.mozilla.org/en-US/seamonkey/browse/*", "addons.mozilla.org/en-US/thunderbird/complete-themes/*"):
        for ts, o in allrows[pat][:2]:
            t = capture(ts, o)
            open(os.path.join(out, "tb_" + re.sub(r"\W", "_", o)[-40:] + ".html"), "w", encoding="utf-8").write(f"<!-- {ts} {o} -->\n" + (t or ""))
    return []
