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
MAP += [
    (r"^customization/skins/linuxutil/x11cursors$|^customization/icons/cursors$|^customization/skins/windows/cursors$", "Cursors", True, None),
    (r"^customization/skins/sysmonitor/rainmeter$", "Rainmeter", True, None),
    (r"^customization/emoticons", "Emoticons", True, None),
    (r"^customization/icons/avatars/messenger$", "MSN / WLM", False, None),
    (r"^customization/icons/(avatars|buddy)", "Avatars", True, None),
    (r"^customization/icons/dock$", "Dock Icons", True, None),
    (r"^customization/icons/ip$", "IconPackager", True, None),
    (r"^customization/icons/os/win$", "Windows Icons", True, None),
    (r"^customization/icons/os/mac$", "Mac Icons", True, None),
    (r"^customization/icons/os/nix$", "Linux Icons", True, None),
    (r"^customization/icons/(other|mp3ext|sigbanners)$", "Icons (Other)", True, None),
    (r"^customization/(skins/cellthemes/iphone|handhelds/iphone)$", "iPhone / iPod Touch Themes", True, None),
    (r"^customization/skins/cellthemes/sony$", "Sony Ericsson Themes", True, None),
    (r"^customization/skins/cellthemes/nokia$", "Nokia Themes", True, None),
    (r"^customization/skins/cellthemes/motorola$", "Motorola Themes", True, None),
    (r"^customization/handhelds/(todaythemes|wisbar)$", "Windows Mobile Themes", True, None),
    (r"^customization/(skins/cellthemes(/others)?|cell/.*|handhelds/(samsung|backgrounds))$", "Mobile Phone Themes", True, None),
    (r"^customization/skins/linuxutil/desktopenv/gnome/", "GNOME / GTK Themes", True, None),
    (r"^customization/skins/linuxutil/desktopenv/kde/", "KDE Themes", True, None),
    (r"^customization/skins/linuxutil/desktopenv/xfce$", "Xfce Themes", True, None),
    (r"^customization/skins/linuxutil/winmanagers/emerald$", "Compiz / Emerald", True, None),
    (r"^customization/skins/linuxutil/winmanagers/openbox$", "Openbox", True, None),
    (r"^customization/skins/(linuxutil/winmanagers/box|themes/(blackbox|fluxbox))$", "Blackbox / Fluxbox", True, None),
    (r"^customization/skins/linuxutil/applications/conky$", "Conky", True, None),
    (r"^customization/skins/linuxutil/applications/docks$", "AWN / Linux Docks", True, None),
    (r"^customization/skins/linuxutil/(applications/(covergloobus|other)|loginmanagers)$", "Linux Applications", True, None),
    (r"^customization/skins/linuxutil/other$", "Linux Themes (Other)", True, None),
]
MAP = [(re.compile(p), a, n, t) for p, a, n, t in MAP]
EXCLUDE = [  # (regex, bucket) for counts of what is left out
    (r"^customization/wallpaper", "wallpaper"), (r"^customization/screenshots", "screenshot"),
    (r"^customization/(handhelds|cell)", "handhelds unmapped"),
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
        core = {"Windows Visual Styles", "Winamp 3/5 (Modern Skins)", "Windows Media Player", "MSN / WLM", "Trillian", "Miranda NG",
                "Yahoo! Messenger", "Adium", "Firefox", "VLC", "CursorXP", "WindowBlinds", "Windows Logon Screens", "Windows Boot Screens",
                "Windows 7 Start Orbs", "ObjectDock", "RocketDock", "Google Chrome"}
        need = sorted({heads[o["id"]]["uuid"] for o, (app, _) in kept if app in core and heads.get(o["id"], {}).get("uuid")})
        def one_dev(u):
            j = A.api(f"/deviation/{u}", mature_content="true")
            return u, j
        with ThreadPoolExecutor(4) as ex2:
            for k, (u, j) in enumerate(ex2.map(one_dev, need)):
                if "_error" not in j and j.get("deviationid"):
                    dev[u] = j
                if k % 200 == 0:
                    print(f"  deviation {k}/{len(need)} ({len(dev)} alive)", flush=True)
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
        prev = prev or h.get("img")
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
            tags=sorted({"deviantART", "Skins"} | set(tags[:15])), extra=extra, category=o["cat"], alive=bool(d), numid=o["id"],
        ))
    # dedupe against the API source (same deviation, by uuid or numeric id in the page url)
    ap = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "deviantart_api.json")
    dup = 0
    if os.path.exists(ap):
        api_items = json.load(open(ap, encoding="utf-8"))
        byid = {}
        for a in api_items:
            byid[a["id"].upper()] = a
            m = re.search(r"-(\d+)$", a["page"].rstrip("/"))
            if m:
                byid["N" + m.group(1)] = a
        for i in items:
            a = byid.get(i["id"].upper()) or byid.get("N%d" % i["numid"])
            if a:
                dup += 1
                i["dup_of_api"] = True
                if len(a.get("description") or "") > len(i["description"]):
                    i["description"] = a["description"]
                i["preview"] = i["preview"] or a.get("preview")
        items = [i for i in items if not i.get("dup_of_api")]
    print("deduped against data/deviantart_api.json:", dup, flush=True)
    # preview check on a sample of 30 Common Crawl-sourced previews
    import urllib.request
    cc_prev = [i for i in items if i["preview"] and not i["alive"]]
    ok = tot = 0
    for i in random.Random(3).sample(cc_prev, min(30, len(cc_prev))):
        tot += 1
        try:
            with urllib.request.urlopen(urllib.request.Request(i["preview"], headers={"User-Agent": ccfetch.UA}), timeout=20) as r:
                ok += r.status == 200 and "image" in (r.headers.get("content-type") or "")
        except Exception:
            pass
    print(f"cc-preview check: {ok}/{tot} load; items with preview {sum(1 for i in items if i['preview'])}/{len(items)}", flush=True)
    for i in items:
        i.pop("numid", None)
    json.dump(items, open(os.path.join(out, "da_categories.json"), "w"), indent=1, ensure_ascii=False, sort_keys=True)
    by_app = Counter(i["app"] for i in items)
    by_path = Counter(i["category"] for i in items)
    summ = {"fetched": len(rows), "deduped_vs_api": dup, "preview_sample": f"{ok}/{tot}", "per_app": by_app, "new_apps": sorted({i["app"] for i in items if i["new_app"]}),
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
