import glob, html, json, os, re, shutil, urllib.parse
from lib import direct_file, load, resolved

state = load("archive_state.json")
RESOLVED = resolved()
DEAD = {"wlm"}  # sources scraped from Wayback captures: link Wayback's nearest snapshot until one is recorded

A = json.load(open("aliases.json", encoding="utf-8"))
TYPE_OF = {t.lower(): ty for ty, tags in A["types"].items() for t in tags + [ty]}  # a source tag that is already a type name ("Skins & Themes") is that type
ALIAS = {k.lower(): v for k, v in A["aliases"].items()}
DROP = {t.lower() for t in A["drop"]}
APP_TAGS = A.get("app_tags", {})
SITE_NAMES = A.get("site_names", {})  # sources whose host alone doesn't tell them apart
HIDDEN = set(json.load(open("hidden.json", encoding="utf-8")))
# titles that are a site's own page/system name, picked up when a capture redirected to it
JUNK_TITLES = {"pafiledb", "home", "index", "404", "not found", "error", "page not found"}


def junk(title):
    return title.strip().lower() in JUNK_TITLES


def archived(page_ts, download_ts, download):
    """True when a copy of the item survives: a real Wayback snapshot of its page or file,
    a Wayback-derived source (placeholder ts "2"), or a file hosted on archive.org."""
    real = lambda t: bool(t) and t[:14].isdigit() and len(t) >= 14
    return real(page_ts) or real(download_ts) or page_ts == "2" or download_ts == "2" or bool(
        re.match(r"https?://([\w-]+\.)?archive\.org/", download or ""))


# download links that don't hand a visitor the file: file hosts whose links open the host's own page (Drive/Dropbox links
# with a saved direct copy are swapped for it before this is checked), dead file hosts, and sites that need a sign-in
# (archive.LOGIN_WALLED)
NO_DIRECT = re.compile(r"^https?://([\w-]+\.)*(mediafire|megaupload|rapidshare|4shared|depositfiles|easy-share|"
                       r"drive\.google|docs\.google|dropbox)\.com/|[?&]attachment_id=", re.I)


def download_kind(download, download_ts):
    """2: a copy of the file itself survives (a Wayback capture of the download link not found to be a web page or bot
    check, a link that is itself a Wayback capture, or a file hosted on archive.org); 1: a link that should hand over
    the file but has no copy yet; 0: no download link, or one that only opens a file host's page or a sign-in."""
    if not download:
        return 0
    if bool(download_ts) and download_ts[:14].isdigit() and len(download_ts) >= 14 or re.match(r"https?://([\w-]+\.)?archive\.org/", download):
        return 2
    return 0 if NO_DIRECT.search(download) else 1


def classify(app, tags):
    """(types, subject tags) for one entry's raw tags."""
    types, subjects = [], []
    for raw in tags:
        k = raw.strip().lower()
        if not k or k in DROP:
            continue
        if k in TYPE_OF:
            types.append(TYPE_OF[k])
            continue
        tag = ALIAS.get(k) or (raw.strip()[:1].upper() + raw.strip()[1:])
        if tag.lower() in TYPE_OF:
            types.append(TYPE_OF[tag.lower()])
        else:
            subjects.append(tag)
    types = list(dict.fromkeys(types)) or [A["default_type"].get(app, "Other")]
    return types, list(dict.fromkeys(APP_TAGS.get(app, []) + subjects))


# Windows version labels for Windows customization, so each Windows program can be filtered by OS.
WINDOWS_APPS = {"Windows Desktop Themes", "Windows Visual Styles", "WindowBlinds", "Windows Logon Screens",
                "Windows Boot Screens", "Windows 7 Start Orbs", "Windows Icons", "CursorXP", "Start menu buttons", "Classic Shell",
                "Curtains", "IconPackager", "Suites", "Sound schemes", "Screensavers", "Gadgets", "RightClick", "Tiles"}
# Vista and Longhorn match inside run-together names too ("winvista", "Lovely_vista7", "LonghornProfessional"),
# but not ViStart (a start menu app), Vista Style Builder (a tool), "vistas" or "altervista"
_V = [("Windows 9x", r"\b(9x|win(dows)?\s?(95|98|me)|windows\s?9x)\b"), ("Windows 2000", r"\b(win(dows)?\s?(2000|2k))\b"),
      ("Windows XP", r"\b(xp|winxp|windowsxp|logonxp|xplogon|windowblindsxp|bootskins?_?xp)\b"), ("Windows Vista", r"(?<!alter)vista(?!s\b|rt|\s?style\s?bui)|longhorn"),
      ("Windows 7", r"\b(win(dows)?\s?7|windows7|seven|startorbs)\b|vista\s?7\b"), ("Windows 8", r"\b(win(dows)?\s?8(\.1)?|windows8\w*)\b"),
      ("Windows 10", r"\b(win(dows)?\s?10|windows10\w*|w10)\b"), ("Windows 11", r"\b(win(dows)?\s?11|windows11\w*|w11)\b")]
_V = [(name, re.compile(rx, re.I)) for name, rx in _V]
VERSIONS = [name for name, _ in _V]
# programs that only run on later Windows, so an older version named on an item is the look it copies, not where it runs
FIRST_WINDOWS = {"Windows Visual Styles": "Windows XP", "Windows Logon Screens": "Windows XP", "Windows Boot Screens": "Windows XP",
                 "CursorXP": "Windows XP", "Start menu buttons": "Windows XP", "Gadgets": "Windows Vista", "Windows 7 Start Orbs": "Windows 7",
                 "Curtains": "Windows 7"}
BARE_VERSION = re.compile(r"^(xp|vista|7|8|8\.1|10|11|win\d+|windows\s?(xp|vista|\d+)\w*)$", re.I)


def windows_versions(e, src):
    """['Windows XP', 'Windows 7', ...] from the item's category path, version tags and title."""
    if e["app"] not in WINDOWS_APPS:
        return []
    if src == "themeworld":
        return ["Windows 9x"]  # classic Plus!-style .theme packs: 9x generation whatever the upload year
    cat = (e.get("extra") or {}).get("Category", "").replace("/", " ").replace("_", " ")
    # a bare "7" or "98" tag is a version; a bare "2000" is usually a year (the Sydney 2000 Olympics)
    tags = " ".join("windows " + t if re.fullmatch(r"(7|8|8\.1|10|11|95|98)", t.strip()) else t for t in e.get("tags") or [])
    topic = (e.get("extra") or {}).get("Topic", "")  # forum sources: the thread a file was posted in names its version
    text = " ".join([cat, tags, e["title"], topic])
    if e["app"] == "Windows 7 Start Orbs":
        text += " windows7"
    found = [name for name, rx in _V if rx.search(text)]
    if "Windows XP" not in found and re.search(r"skins windows visualstyles?$", cat):
        found = ["Windows XP"] + found  # deviantART's plain Windows > Visual Styles category predates its Vista/7 ones
    if found in ([], ["Windows Vista"]) and "LogonStudio" in (e.get("tags") or []) and "LogonStudio XP" not in e["tags"]:
        found = ["Windows Vista", "Windows 7"]  # LogonStudio's non-XP edition (Vista/7)
    floor = FIRST_WINDOWS.get(e["app"])
    if floor:  # e.g. a "Windows 98" visual style is a Windows 10 style that looks like 98: visual styles began with XP
        found = [v for v in found if VERSIONS.index(v) >= VERSIONS.index(floor)]
    if any(VERSIONS.index(v) >= VERSIONS.index("Windows Vista") for v in found):
        found = [v for v in found if v not in ("Windows 9x", "Windows 2000")]  # "Windows 95 Christmas Themepack (Windows 7)": 95 is the look
    return found


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def front_matter(text):
    """({key: value}, body) from a '---' header of 'key: value' lines."""
    if not text.startswith("---"):
        return {}, text
    head, _, body = text[3:].partition("\n---")
    meta = {}
    for line in head.strip().splitlines():
        k, sep, v = line.partition(":")
        if sep and v.strip():
            meta[k.strip().lower()] = v.strip()
    return meta, body.lstrip("\n")


def item_overrides():
    """items/<id>.md: community edits. Front matter overrides title/date/type/tags."""
    out = {}
    for p in glob.glob("items/*.md"):
        meta, _ = front_matter(open(p, encoding="utf-8").read())
        out[os.path.basename(p)[:-3]] = meta
    return out


def write_section_pages(entries):
    """site/<src>/, app/<slug>/, type/<slug>/: copies of index.html one level down so each section has a real URL."""
    page = open("index.html", encoding="utf-8").read().replace("<head>", '<head>\n<base href="../../">', 1)
    for kind in ("site", "app", "type"):
        shutil.rmtree(kind, ignore_errors=True)
    keys = {("site", e["s"]) for e in entries} | {("app", e["k"]) for e in entries} | {("type", slug(t)) for e in entries for t in e["y"]}
    for kind, key in keys:
        os.makedirs(f"{kind}/{key}", exist_ok=True)
        open(f"{kind}/{key}/index.html", "w", encoding="utf-8").write(page)
    os.makedirs("item", exist_ok=True)
    open("item/index.html", "w", encoding="utf-8").write(page.replace('<base href="../../">', '<base href="../">'))


def host(e):
    if e["s"] in SITE_NAMES:
        return SITE_NAMES[e["s"]]
    u = e.get("p") or e.get("l") or ""
    # pages rebuilt from Wayback captures are named after the site they came from
    u = re.sub(r"^https?://web\.archive\.org/web/\d+[a-z_]*/", "", u)
    try:
        return urllib.parse.urlsplit(u if "://" in u else "http://" + u).hostname.removeprefix("www.")
    except AttributeError:
        return e["s"]


def write_index(rows):
    """idx/manifest.json (counts for the directory), idx/app/<slug>.json (full rows),
    idx/index.json (compact rows for filtering and search across programs)."""
    shutil.rmtree("idx", ignore_errors=True)
    os.makedirs("idx/app")
    apps, sites, types = {}, {}, {}
    for r in rows:
        a = apps.setdefault(r["k"], {"slug": r["k"], "name": r["a"], "count": 0, "types": {}})
        a["count"] += 1
        for t in r["y"]:
            a["types"][t] = a["types"].get(t, 0) + 1
            types[t] = types.get(t, 0) + 1
        s = sites.setdefault(r["s"], {"name": host(r), "count": 0, "apps": set()})
        s["count"] += 1
        s["apps"].add(r["k"])
    for slug_, a in apps.items():
        dump(f"idx/app/{slug_}.json", [r for r in rows if r["k"] == slug_])
    for s in sites.values():
        s["apps"] = sorted(s["apps"])
    dump("idx/manifest.json", {
        "total": len(rows), "archived": sum(1 for r in rows if r.get("z")),
        "downloads": sum(1 for r in rows if r.get("f")), "files_saved": sum(1 for r in rows if r.get("f") == 2),
        "apps": sorted(apps.values(), key=lambda a: -a["count"]),
        "types": dict(sorted(types.items(), key=lambda kv: -kv[1])), "sites": sites,
        "pages": sorted(os.path.basename(p)[:-3] for p in glob.glob("pages/site-*.md")),
    })
    dump("idx/index.json", [[r["i"], r["t"], r["k"], r["s"], r["d"], r["y"], r["g"], r.get("z", 0), r.get("f", 0)] for r in rows])


def dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"), ensure_ascii=False)


OVERRIDES = item_overrides()
PREVIEWS = {os.path.basename(p)[:-4] for p in glob.glob("previews/*.png")}
split = lambda v: [x.strip() for x in v.split(",") if x.strip()]
out = []
for f in sorted(glob.glob("data/*.json")):
    if f.endswith("archive_state.json"):
        continue
    src = os.path.basename(f)[:-5]
    dead = src in DEAD
    for e in json.load(open(f, encoding="utf-8")):
        if HIDDEN & {e.get("page"), e.get("download")} or junk(e["title"]):
            continue
        mirror = (e.get("extra") or {}).get("Mirror")
        # no download link of its own: a saved mirror (see archive.all_urls) stands in for it
        dl = e.get("download") or (mirror if (state.get(mirror or "") or {}).get("ts") else None)
        # a saved copy of the file itself beats a saved copy of the file host's page
        direct = direct_file(e.get("download")) or RESOLVED.get(e["id"])
        if direct and (state.get(direct) or {}).get("ts") and (state.get(direct) or {}).get("vetted") not in ("html", "blocked"):
            dl = direct

        def ts(k):
            s = state.get((dl if k == "download" else e.get(k)) or "") or {}
            # a download whose capture turned out to be a web page (login wall, file-host page) isn't the file,
            # and a capture of the site's bot check isn't the page either
            if k == "download" and s.get("vetted") == "html" or s.get("vetted") == "blocked":
                return None
            if s.get("ts"):
                return s["ts"] + ("|" + s["u"] if s.get("u") else "")
            return "2" if dead and e.get(k) else None
        # some scrapers keep HTML entities ("&amp;"); themes escape on output, so store plain text
        e["title"] = html.unescape(e["title"])
        if e.get("extra"):
            e["extra"] = {html.unescape(k): html.unescape(str(v)) for k, v in e["extra"].items()}
        y, g = classify(e["app"], e.get("tags") or [])
        wv = windows_versions(e, src)
        if wv:
            g = list(dict.fromkeys(wv + [t for t in g if not BARE_VERSION.match(t)]))
        if (e.get("date") or "")[:4] < "1990":
            e["date"] = ""  # epoch placeholders (1969/1970) from broken source dates
        o = OVERRIDES.get(e["id"], {})
        row = dict(
            i=e["id"], s=src, a=e["app"], k=slug(e["app"]), t=o.get("title", e["title"]), d=o.get("date", e.get("date") or ""),
            y=split(o["type"]) if "type" in o else y, g=split(o["tags"]) if "tags" in o else g,
            p=e.get("page"), v=f"previews/{e['id']}.png" if e["id"] in PREVIEWS else e.get("preview"), l=dl,
            tp=ts("page"), tv=None if e["id"] in PREVIEWS else ts("preview"), tl=ts("download"),
        )
        if archived(row["tp"], row["tl"], row["l"]):
            row["z"] = 1
        if download_kind(row["l"], row["tl"]):
            row["f"] = download_kind(row["l"], row["tl"])
        if e.get("description"):
            row["n"] = e["description"]
        if e.get("extra"):
            row["x"] = e["extra"]
        if e["id"] in OVERRIDES:
            row["m"] = 1
        out.append(row)

if __name__ == "__main__":
    assert classify("x", ["Smileys", "varios", "Customise", "anime"]) == (["Emoticons"], ["Misc", "Anime"])
    assert classify("Windows Desktop Themes", ["music"]) == (["Skins & Themes"], ["Music"])
    assert windows_versions({"app": "Windows Visual Styles", "title": "Solace for XP, Vista and Win7", "tags": []}, "x") == ["Windows XP", "Windows Vista", "Windows 7"]
    assert windows_versions({"app": "Windows Visual Styles", "title": "Mint", "tags": ["10"]}, "x") == ["Windows 10"]
    assert windows_versions({"app": "Windows Logon Screens", "title": "Blue", "tags": [], "extra": {"Category": "customization/skins/windows/logonxp"}}, "x") == ["Windows XP"]
    assert windows_versions({"app": "Start menu buttons", "title": "Luna Silver", "tags": ["Classic Shell"], "extra": {"Topic": "Windows XP Style Button compilation"}}, "classicshell") == ["Windows XP"]
    assert windows_versions({"app": "Windows Desktop Themes", "title": "Vista feel", "tags": [], "date": "2007-05-01"}, "themeworld") == ["Windows 9x"]
    for t in ("winvista", "WinVistaLogins", "DZVista Pink", "Lovely_vista7", "LonghornProfessional BS", "QueVista 4"):
        assert "Windows Vista" in windows_versions({"app": "Windows Logon Screens", "title": t, "tags": []}, "x"), t
    assert windows_versions({"app": "Windows Logon Screens", "title": "Deadpool_vista7", "tags": ["LogonStudio"]}, "x") == ["Windows Vista", "Windows 7"]
    assert windows_versions({"app": "Windows Logon Screens", "title": "Borg_vista", "tags": ["LogonStudio"]}, "x") == ["Windows Vista", "Windows 7"]
    assert windows_versions({"app": "Windows Logon Screens", "title": "Borg_vista", "tags": ["LogonStudio", "LogonStudio XP"]}, "x") == ["Windows XP", "Windows Vista"]
    assert windows_versions({"app": "Windows Visual Styles", "title": "MilkVista 2.0", "tags": [], "extra": {"Category": "customization/skins/windows/visualstyle"}}, "x") == ["Windows XP", "Windows Vista"]
    for t in ("Vistart", "Aero7 for ViStart and ViGlance", "Night Vistas", "Altervista Icon"):
        assert "Windows Vista" not in windows_versions({"app": "Windows Visual Styles", "title": t, "tags": []}, "x"), t
    assert "Windows Vista" not in windows_versions({"app": "Windows Visual Styles", "title": "Olive", "tags": ["vistastylebuiilder", "windowsxp"]}, "x")
    assert windows_versions({"app": "Windows Desktop Themes", "title": "Aurora", "tags": ["Windows Vista", "Themes"]}, "themexp") == ["Windows Vista"]
    assert classify("x", []) == (["Other"], [])
    assert classify("Windows Visual Styles", ["Skins & Themes", "DeviantART"]) == (["Skins & Themes"], ["DeviantART"])
    assert classify("Windows Visual Styles", ["Windows XP", "Visual Styles"])[0] == ["Skins & Themes"]
    assert classify("Windows Icons", ["ExplorerBar"])[0] == ["Icons"]
    assert classify("WindowBlinds", ["Windows XP"])[0] == ["Skins & Themes"]
    for t, tags in (("Turbo Windows Theme for Windows 7", ["10", "7", "win7", "windows98"]), ("Windows 2000 Beta Windows 7 Theme", ["windows2000", "windows98", "windows7"]),
                    ("Easter 2002 Windows 10 Theme", ["95", "98", "windowsme", "windows10", "windowsxp"]), ("Sydney 2000 Windows 10 Theme", ["10", "2000", "windows10"])):
        v = windows_versions({"app": "Windows Visual Styles", "title": t, "tags": tags}, "x")
        assert "Windows 9x" not in v and "Windows 2000" not in v and v[-1] in ("Windows 7", "Windows 10"), (t, v)
    assert windows_versions({"app": "Windows Desktop Themes", "title": "Windows 95 Christmas Themepacks (Windows 7)", "tags": ["win95", "win7"]}, "x") == ["Windows 7"]
    assert windows_versions({"app": "Windows Boot Screens", "title": "Windows 98", "tags": ["BootSkins XP"]}, "x") == ["Windows XP"]
    assert windows_versions({"app": "IconPackager", "title": "Win3D Dusk 9x", "tags": ["IconPackager"]}, "x") == ["Windows 9x"]
    assert windows_versions({"app": "Sound schemes", "title": "Windows 98", "tags": []}, "x") == ["Windows 9x"]
    assert junk("paFileDB") and junk(" Home ") and not junk("Home Sweet Home") and not junk(":)")
    assert archived("20090101000000", None, None) and archived(None, "20100101000000|http://x/y.zip", "http://x/y.zip")
    assert archived("2", None, None) and archived(None, None, "https://archive.org/download/item/f.wal")
    assert not archived(None, None, "http://example.com/f.zip") and not archived("", "", None)
    assert not archived(None, None, "http://notarchive.org/f.zip") and not archived("2009", None, None)
    assert download_kind("http://x/y.zip", "20100101000000|http://x/y.zip") == 2 and download_kind("http://x/y.zip", None) == 1
    assert download_kind("https://web.archive.org/web/2004/http://x/y.xpi", None) == 2 and download_kind("https://archive.org/download/a/b.wal", None) == 2
    assert download_kind(None, None) == 0 and download_kind("http://x/y.zip", "2") == 1
    for u in ("http://www.mediafire.com/?abc", "https://drive.google.com/file/d/abcdefghijklmnopqrstuv/view", "https://www.dropbox.com/s/a/b.zip",
              "http://desktopthemes.co/?attachment_id=5", "http://rapidshare.com/files/1/a.rar"):
        assert download_kind(u, None) == 0, u
    assert download_kind("https://www.wincustomize.com/explore/windowblinds/1/download", None) == 1  # serves the file to guests
    assert download_kind("https://www.dropbox.com/s/a/b.zip?dl=1", "20200101000000") == 2  # its saved direct copy
    assert front_matter("---\ntitle: A: B\ntags: x, y\n---\nbody") == ({"title": "A: B", "tags": "x, y"}, "body")
    write_index(out)
    themes = []
    for p in sorted(glob.glob("themes/*/theme.js")):
        m = re.match(r"// label: (.+)", open(p, encoding="utf-8").readline())
        name = p.split("/")[1]
        themes.append([name, m.group(1).strip() if m else name, os.path.exists(f"themes/{name}/modern.css")])
    dump("themes/index.json", sorted(themes, key=lambda t: t[0] != "default"))
    write_section_pages(out)
    print(len(out), "entries,", sum(os.path.getsize(p) for p in glob.glob("idx/**/*.json", recursive=True)) // 1024, "KB in idx/")
