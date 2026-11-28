"""Map deviantART category paths (from ccfetch.py) to museum apps and enrich kept items via the dA API.

  python3 da_categories.py CATEGORIES.jsonl.gz POINTERS.tsv.gz OUTDIR [--no-api]
Writes OUTDIR/da_categories.json (candidates), da_summary.json (counts), da_samples.txt.
Dry: never writes data/*.json.
"""
import gzip, json, os, random, re, sys, time
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ccfetch

VS = "Windows Visual Styles"
TITLE_VS = re.compile(r"style|theme|msstyles|visual|aero|uxtheme|skin|\bvs\b", re.I)
# (path regex, app, new_app, title regex that must match or None)
MAP = [
    (r"^customization/skins/(windows/(windows7/)?visualstyle|windows/windows7/visualstyle|windows7/visualstyle|windows/windows8/visualstyles8|windows8/visualstyles8|windows8/visualstyles8|vistautil/visstyles)$", VS, False, None),
    (r"^customization/skins/(windows/(windows7|windows8|win10|winstyles|other|windowvista|apps)|windows/windows(7|8)/other|windows7/other|windows8|windows8/other|windows7|vistautil/misc)$", VS, False, TITLE_VS),
    (r"^customization/skins/media/winamp/wamodern$", "Winamp 3/5 (Modern Skins)", False, None),
    (r"^customization/skins/media/wmp/", "Windows Media Player", False, None),
    (r"^customization/skins/media/sonique", "Sonique", False, None),
    (r"^customization/skins/media/vlcmedia$", "VLC", False, None),
    (r"^customization/skins/im/msn$", "MSN / WLM", False, None),
    (r"^customization/skins/im/trillian", "Trillian", False, None),
    (r"^customization/skins/im/miranda", "Miranda NG", False, None),
    (r"^customization/skins/im/yahoo$", "Yahoo! Messenger", False, None),
    (r"^customization/skins/macutilities/adium$", "Adium", False, None),
    (r"^customization/skins/web/firefox$", "Firefox", False, None),
    (r"^customization/skins/windows/cursorxp$", "CursorXP", False, None),
    (r"^customization/skins/(windows/windowblinds(xp)?|windows/windowblinds|vistautil/windowblindsvista|windows7/windowblinds7|windows/windows7/windowblinds7)$", "WindowBlinds", True, None),
    (r"^customization/skins/(windows/logonxp|windows/xplogon|vistautil/vistalogon)$", "Windows Logon Screens", True, None),
    (r"^customization/skins/windows/bootskin$", "Windows Boot Screens", True, None),
    (r"^customization/skins/(windows/windows7/startorbs|windows7/startorbs)$", "Windows 7 Start Orbs", True, None),
    (r"^customization/skins/applaunchers/objectdock$", "ObjectDock", True, None),
    (r"^customization/skins/applaunchers/rocketdock$", "RocketDock", True, None),
    (r"^customization/skins/web/googlechrome$", "Google Chrome", True, None),
]
MAP = [(re.compile(p), a, n, t) for p, a, n, t in MAP]
EXCLUDE = [  # (regex, bucket) for counts of what is left out
    (r"^customization/wallpaper", "wallpaper"), (r"^customization/screenshots", "screenshot"),
    (r"^customization/skins/sysmonitor/rainmeter", "rainmeter"),
    (r"^customization/skins/linuxutil", "linuxutil"),
    (r"^customization/(handhelds|cell)|^customization/skins/cellthemes", "cellthemes/handhelds"),
    (r"^customization/emoticons", "emoticons"), (r"^customization/icons", "icons"),
    (r"^customization/skins/media/winamp/classic", "winamp classic"),
]
EXCLUDE = [(re.compile(p), b) for p, b in EXCLUDE]


def author(url):
    m = re.match(r"https?://([^./]+)\.deviantart\.com/art/", url) or re.match(r"https?://(?:www\.)?deviantart\.com/([^/]+)/art/", url)
    return m.group(1) if m else ""


def classify(cat, title):
    for rx, app, new, trx in MAP:
        if rx.search(cat):
            if trx and not trx.search(title or ""):
                return None, "ambiguous bucket, title does not match"
            return (app, new), ""
    for rx, b in EXCLUDE:
        if rx.search(cat):
            return None, b
    return None, "other"


def main():
    cats, ptrs, out = sys.argv[1], sys.argv[2], sys.argv[3]
    api_on = "--no-api" not in sys.argv
    os.makedirs(out, exist_ok=True)
    rows = {}
    for l in gzip.open(cats, "rt"):
        o = json.loads(l); rows[o["id"]] = o
    pcat = Counter(o.get("cat", "?") for o in rows.values())
    kept, left = [], Counter()
    for o in rows.values():
        c = o.get("cat") or ""
        if not c.startswith("customization/"):
            left["not customization"] += 1
            continue
        r, why = classify(c, o.get("title", ""))
        if r:
            kept.append((o, r))
        else:
            left[why] += 1
    print("fetched", len(rows), "kept", len(kept), "left out", dict(left), flush=True)
    # re-read heads of kept items for uuid / preview / description
    want = {o["id"] for o, _ in kept}
    ptr = {}
    for l in gzip.open(ptrs, "rt"):
        i = l.split("\t", 1)[0]
        if int(i) in want:
            r = l.rstrip("\n").split("\t"); ptr[int(i)] = r
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as ex:
        heads = dict(zip([o["id"] for o, _ in kept], ex.map(lambda i: ccfetch.one(ptr[i]), [o["id"] for o, _ in kept])))
    print("heads read", len(heads), "with uuid", sum(1 for h in heads.values() if h.get("uuid")), flush=True)
    dev, meta = {}, {}
    if api_on:
        from sources import deviantart_api as A
        A.token()
        uu = sorted({h["uuid"] for h in heads.values() if h.get("uuid")})
        for i in range(0, len(uu), 50):
            j = A.api("/deviation/metadata", **{"deviationids[]": uu[i:i + 50]}, ext_submission="false", ext_camera="false", ext_stats="false", ext_collection="false")
            for m in j.get("metadata", []):
                meta[m["deviationid"].upper()] = m
            if (i // 50) % 10 == 0:
                print(f"  metadata {i}/{len(uu)}", flush=True)
        for k, u in enumerate(uu):
            j = A.api(f"/deviation/{u}", mature_content="true")
            if "_error" not in j and j.get("deviationid"):
                dev[u] = j
            if k % 200 == 0:
                print(f"  deviation {k}/{len(uu)} ({len(dev)} alive)", flush=True)
        print("api: metadata", len(meta), "deviations", len(dev), flush=True)
    items = []
    for o, (app, new) in kept:
        h = heads.get(o["id"], {})
        u = h.get("uuid")
        d, m = dev.get(u, {}), meta.get(u, {})
        a = author(o["url"])
        slug = re.search(r"/art/([^/?#]+)", o["url"])
        page = d.get("url") or (f"https://www.deviantart.com/{a}/art/{slug.group(1)}" if a and slug else o["url"])
        thumbs = sorted(d.get("thumbs") or [], key=lambda x: abs(x.get("width", 0) - 300))
        prev = (thumbs[0]["src"] if thumbs else None) or (d.get("preview") or {}).get("src") if d else None
        ts = d.get("published_time")
        date = time.strftime("%Y-%m-%d", time.gmtime(int(ts))) if ts and str(ts).isdigit() else (time.strftime("%Y-%m-%d", time.gmtime(o["sub"])) if o.get("sub") else o.get("cap", ""))
        tags = [t["tag_name"] for t in m.get("tags", []) if t.get("tag_name")]
        extra = {"Author": (d.get("author") or {}).get("username") or a, "Category": (o.get("catt") or o["cat"])}
        if d.get("stats", {}).get("favourites") is not None:
            extra["Favourites"] = str(d["stats"]["favourites"])
        if d:
            extra["Downloadable"] = "yes" if d.get("is_downloadable") else "no"
        items.append(dict(
            app=app, new_app=new, id=f"da-{u}" if u else f"da-n{o['id']}", title=d.get("title") or o.get("title") or "Untitled",
            date=date, page=page, preview=prev, download=None,
            description=ccfetch.html.unescape(__import__("sources.deviantart_api", fromlist=["plain"]).plain(m.get("description")))[:500] if m else "",
            tags=sorted({"deviantART", "Skins"} | set(tags[:15])), extra=extra, category=o["cat"], alive=bool(d),
        ))
    json.dump(items, open(os.path.join(out, "da_categories.json"), "w"), indent=1, ensure_ascii=False, sort_keys=True)
    by_app = Counter(i["app"] for i in items)
    by_path = Counter(i["category"] for i in items)
    summ = {"fetched": len(rows), "per_app": by_app, "new_apps": sorted({i["app"] for i in items if i["new_app"]}),
            "left_out": left, "customization_paths": {k: v for k, v in sorted(pcat.items()) if k.startswith("customization/")}}
    json.dump(summ, open(os.path.join(out, "da_summary.json"), "w"), indent=1, sort_keys=True)
    random.seed(7)
    with open(os.path.join(out, "da_samples.txt"), "w") as f:
        for app in sorted(by_app):
            pool = [i for i in items if i["app"] == app]
            f.write(f"== {app} ({len(pool)})\n")
            for i in random.sample(pool, min(40, len(pool))):
                f.write(f"{app} | {i['category']} | {i['title'][:70]} | {i['page']}\n")
    print("per app:", dict(by_app))
    print("top paths:", by_path.most_common(40))


if __name__ == "__main__":
    main()
