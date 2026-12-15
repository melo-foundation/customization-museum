"""Find URLs of customization files (skins, themes, icon and cursor packs) in Common Crawl's URL index.

  python3 ccscan.py CRAWL [MAX_FILES] [STRIDE] [OFFSET|auto]
                                        -> ccscan-<CRAWL>.tsv     (ext, host, url, status, mime)
                                           ccscan-<CRAWL>.done    (index files finished; a rerun skips them)
                                           ccscan-<CRAWL>.failed  (index files given up on in this run)
  python3 ccscan.py --test              -> check the url matcher on sample urls (no network)

Common Crawl answers 503 "slow down" (and later 403) when too many requests come from one place. The first
scans (Nov 2026) read each index file with many small range requests and ended at the first such answer,
after about 2% of each crawl's index. Now each index file is fetched whole in one request (retried with
growing waits) and queried locally, and a run that keeps failing stops early and leaves the rest to a rerun
(the workflow's resume_run input).

The index files of a crawl are sorted by reversed host name, so the first files only cover a few
top-level domains. STRIDE N scans every Nth file across the whole crawl: a quick, even sample of hosts.
OFFSET picks which file of each N to start from. "auto" picks, per crawl, a slice that no earlier run
(its .done file, from resume_run) has scanned yet, staggered from crawl to crawl so that together the crawls
cover different parts of the host space. Each auto pass costs about the same as the first sample.
"""
import gzip, os, random, re, sys, time, urllib.request, zlib

# Extensions that only ever mean a skin, theme or similar customization file.
FIRST_EXTS = [  # the original list (first scans, Nov 2026)
    "plsk", "plsc", "mct", "mco", "tsz", "ysz", "ipz", "mts", "wmz", "wms", "vlt", "fth",
    "sqinterface", "qsk", "qsf", "msstyles", "themepack", "deskthemepack", "wba", "uis", "iptheme",
    "dxtheme", "dxpack", "rmskin", "lsz", "widget", "nth", "thm", "ptf", "tsk",
    "adiummessagestyle", "adiumemoticonset", "adiumicon", "adiumsoundset", "adiumstatusicons", "listtheme", "listlayout",
]
# Original extensions that the first full sample (Dec 2026) showed are mostly something else:
# .thm (camera thumbnails, a clothing shop's pages), .mts (AVCHD video), .wba (document ids).
NOISY_FIRST = ["thm", "mts", "wba"]
EXTS = [e for e in FIRST_EXTS if e not in NOISY_FIRST] + [
    # media players
    "wsz", "wal",                          # Winamp classic / modern (also XMMS, Audacious, Webamp)
    "milk",                                # MilkDrop presets
    "xmpskin",                             # XMPlay
    "kjofol",                              # K-Jofol
    "rjs",                                 # RealPlayer / RealJukebox
    "bsz",                                 # BSplayer
    "ksf",                                 # KMPlayer
    "acs2", "acs3", "acs4", "acs5",        # AIMP 2 to 5
    "mmip",                                # MediaMonkey skins and add-ons
    "fb2k-component",                      # foobar2000 components
    "btskin",                              # uTorrent / BitTorrent
    # phones and consoles
    "utz",                                 # Sony Ericsson themes
    "p3t",                                 # PlayStation 3 themes
    # desktop
    "gadget",                              # Windows Sidebar gadgets
    "bootskin", "logonxp",                 # Stardock BootSkin, LogonStudio
    "cursorfx", "curxptheme", "ani",       # CursorFX, CursorXP, animated cursors
    "emerald", "edj", "etheme",            # Emerald (Compiz), Enlightenment 17 and 16
    # messengers
    "jisp",                                # Psi / Jabber icon and emoticon sets
]
# Extensions that also have other common uses: kept only when the path names a skin or theme.
KW_EXTS = NOISY_FIRST + [
    "gg",                                  # Google Desktop gadgets (also .gg domain names in paths)
    "dream",                               # DeskScapes dreams
    "icl",                                 # icon libraries (also Clean source code)
    "acs",                                 # AIMP 1 skins (also Microsoft Agent characters)
    "sgf",                                 # Sonique skins (also Go game records)
    "fat",                                 # FreeAmp / Zinf themes
    "ctf",                                 # PSP custom themes
    "theme",                               # Windows .theme files (also Drupal code); the name itself counts
    "cur",                                 # cursors
    "jar", "xpi", "crx",                   # Mozilla / Netscape / Chrome themes
    "sis", "sisx", "cab",                  # Symbian and Windows Mobile theme installers
    "zip", "rar", "7z", "tgz", "tar.gz", "tar.bz2", "tbz2", "tar.xz", "lha", "lzh",  # skin, theme and icon packs
]
KEYWORDS = re.compile(
    r"skin|theme|(?<![a-z])icons?(?![a-z])|iconset|iconpack|icon[-_ ]pack|cursor|emoticon|smiley|"
    r"visual[-_ ]?style|msstyle|windowblind|winamp|sonique|freeamp|zinf|aimp|(?<![a-z])psp(?![a-z])|"
    r"personas?(?![a-z])|kde-look|gnome-look|xfce-look|box-look"
)
# Never a museum file, whatever the extension: Office "save as web page" folders, source code browsers.
DENY_ALL = re.compile(r"[._]files/|/-/(blob|commits|tree|raw)/|/(blob|commits|tree)/[0-9a-f]{7,}/|/\+/|/image\d+\.wmz$")
DENY_HOSTS = re.compile(r"(^|\.)(googlesource\.com|cpansearch\.perl\.org|downloads\.wordpress\.org|sheplers\.com)$|^gitlab\.")
# Website templates and the like: themes, but not the kind the museum collects.
DENY = re.compile(
    r"wordpress|wp-content|/wp/|joomla|drupal|magento|prestashop|opencart|shopify|woocommerce|"
    r"template|bootstrap|html5|/css/|jquery|hugo|jekyll|blogger|tumblr|vbulletin|phpbb|mybb|xenforo|"
    r"moodle|typo3|concrete5|mediawiki|dokuwiki|android|\.apk|minecraft|texture|resourcepack|favicon"
)
ALL = EXTS + KW_EXTS
PREFILTER = r"\.(" + "|".join(re.escape(e) for e in sorted(ALL, key=len, reverse=True)) + r")$"
TAIL = re.compile(PREFILTER)
KW_SET = set(KW_EXTS)
# Android package names such as /app/com.example.clock.widget (app stores like appbrain.com)
PACKAGE = re.compile(r"/[a-z][a-z0-9_]*(\.[a-z0-9_]+){2,}\.(widget|theme|dream|gg)$")
DRUPAL = re.compile(r"/sites/|/core/themes/|/([^/]+)/\1\.theme$")  # Drupal keeps <name>/<name>.theme
BASE = "https://data.commoncrawl.org/"
UA = "customization-museum ccscan (+https://github.com/melo-foundation/customization-museum)"


def classify(path, host=""):
    """Extension label for a url, or None when it is not a customization file.
    Keyword-gated extensions count when the host or the path names a skin or theme (skins16.wincustomize.com)."""
    p = path.lower()
    h = (host or "").lower()
    m = TAIL.search(p)
    if not m:
        return None
    ext = m.group(1)
    if PACKAGE.search(p) or DENY_ALL.search(p) or DENY_HOSTS.search(h):
        return None
    if ext in KW_SET:
        if DENY.search(p) or (ext == "theme" and DRUPAL.search(p)):
            return None
        if ext != "theme" and not KEYWORDS.search(h + p[: m.start()]):
            return None
    return ext


def get(url, tries=8):
    for a in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read()
        except Exception as e:
            if a == tries - 1:
                raise
            wait = min(600, 20 * 2 ** a) + random.uniform(0, 10)
            print(f"  {url}: {e}; retry in {wait:.0f}s", flush=True)
            time.sleep(wait)


def download(url, dest):
    """Fetch a whole index file with one request; many small range reads is what Common Crawl slows down."""
    for a in range(8):
        try:
            t = time.time()
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as o:
                n = 0
                while chunk := r.read(1 << 20):
                    o.write(chunk)
                    n += len(chunk)
            return n, time.time() - t
        except Exception as e:
            wait = min(900, 30 * 2 ** a) + random.uniform(0, 30)
            print(f"  {url.rsplit('/', 1)[1]}: {str(e)[:160]}; retry in {wait:.0f}s", flush=True)
            time.sleep(wait)
    return None, None


def pick_offset(crawl, files, stride, done):
    start = zlib.crc32(crawl.encode()) % stride
    for k in range(stride):
        o = (start + k) % stride
        if not any(f.rsplit("/", 1)[1] in done for f in files[o::stride]):
            return o
    return start


def scan(crawl, limit, stride=1, offset="0"):
    import duckdb

    listing = get(f"{BASE}crawl-data/{crawl}/cc-index-table.paths.gz")
    files = [BASE + p for p in gzip.decompress(listing).decode().split() if "/subset=warc/" in p]
    done_path = f"ccscan-{crawl}.done"
    done = set(open(done_path).read().split()) if os.path.exists(done_path) else set()
    off = pick_offset(crawl, files, stride, done) if offset == "auto" else int(offset or 0)
    print(f"{crawl}: every {stride} index files from offset {off}", flush=True)
    files = files[off::stride]
    files = files[:limit] if limit else files
    todo = [f for f in files if f.rsplit("/", 1)[1] not in done]
    print(crawl, len(files), "index files,", len(files) - len(todo), "already done,", len(todo), "to scan", flush=True)

    con = duckdb.connect()
    out, donef, failedf = (open(f"ccscan-{crawl}.{x}", "a") for x in ("tsv", "done", "failed"))
    tmp = f"ccscan-{crawl}.parquet.part"
    hits = scanned = failed = streak = 0
    for i, f in enumerate(todo):
        name = f.rsplit("/", 1)[1]
        size, secs = download(f, tmp)
        if size is None:
            failed += 1
            streak += 1
            failedf.write(name + "\n")
            failedf.flush()
            if streak >= 3:
                print("3 index files in a row failed; stopping so a rerun can resume", flush=True)
                break
            continue
        streak = 0
        # url is rebuilt from its parts (cheaper than reading the full url column)
        rows = con.execute(
            "SELECT url_path, url_host_name, url_protocol, url_port, url_query, fetch_status, content_mime_detected "
            "FROM read_parquet(?) WHERE regexp_matches(lower(url_path), ?)", [tmp, PREFILTER]
        ).fetchall()
        os.remove(tmp)
        for path, host, proto, port, query, status, mime in rows:
            ext = classify(path or "", host)
            if ext:
                url = f"{proto or 'http'}://{host}{':' + str(port) if port else ''}{path}{'?' + query if query else ''}"
                out.write("\t".join(str(x) for x in (ext, host, url, status, mime)) + "\n")
                hits += 1
        out.flush()
        donef.write(name + "\n")
        donef.flush()
        scanned += 1
        print(f"{i + 1}/{len(todo)} files, {hits} hits ({size / 1e6:.0f} MB in {secs:.0f}s)", flush=True)
        time.sleep(3)
    total_done = len(files) - len(todo) + scanned
    print(f"RESULT {crawl}: {total_done}/{len(files)} index files done, {failed} failed this run, "
          f"{hits} hits this run", flush=True)


SAMPLES = {
    "/skins/Bento.wsz": "wsz",
    "/files/winamp3/Element.WAL": "wal",
    "/download/AeroGlass.msstyles": "msstyles",
    "/themes/Luna%20Royale.theme": "theme",
    "/sites/all/themes/zen/zen.theme": None,  # Drupal
    "/themes/bartik/bartik.theme": None,
    "/addons/firefox/themes/noia-2.0.jar": "jar",
    "/lib/commons-io-2.4.jar": None,
    "/downloads/classic_theme-1.2-fx.xpi": "xpi",
    "/downloads/adblock.xpi": None,
    "/files/icons/crystal-icons-0.9.tar.gz": "tar.gz",
    "/downloads/silicon-valley.zip": None,
    "/releases/linux-4.2.tar.gz": None,
    "/wp-content/themes/twentyten.zip": None,
    "/download/theme-forest-html5-template.zip": None,
    "/skins/sonique/Kaos.sgf": "sgf",
    "/games/go/kgs-2004-01-01.sgf": None,
    "/cursors/Dino.ani": "ani",
    "/cursors/aero_arrow.cur": "cur",
    "/favicon.cur": None,
    "/media/Golden_Phoenix.CursorFX": "cursorfx",
    "/gadgets/clock.gadget": "gadget",
    "/aimp/skins/Spring.acs3": "acs3",
    "/agent/merlin.acs": None,
    "/skins/aimp/dark.acs": "acs",
    "/themes/s60/Blue.sis": "sis",
    "/apps/s60/snake.sis": None,
    "/downloads/personal-finance.zip": None,
    "/ps3/themes/Halo.p3t": "p3t",
    "/files/presets/Geiss - Spiral.milk": "milk",
    "/page.html": None,
    "/Mens/Jeans/pc/477/478.thm": None,
    "/files/themes/nokia_blue.thm": "thm",
    "/domain/otilap.gg": None,
    "/help/install_help/ord.anddev.andweather.widget": None,
    "/bhandari_files/image246.wmz": None,
    "/skins/wmp/modernblue.wmz": "wmz",
    "/quebec-2016_files/themedata.thmx": None,
    "/ex2/videos/Natural-Video/00017.MTS": None,
    "/17795.wba": None,
    "/clean/-/blob/abf857b0/Libraries/Gast/Gen.icl": None,
    "/app/digital-clock/com.maize.digitalclock.widget": None,
    "/app/go-launcher-theme/com.gau.go.launcherex.theme": None,
    "/files/Luna.Royale.theme": "theme",
    "/files/foo_ui_columns.fb2k-component": "fb2k-component",
}


def test():
    bad = [(p, want, classify(p)) for p, want in SAMPLES.items() if classify(p) != want]
    for p, want, got in bad:
        print(f"FAIL {p}: want {want}, got {got}")
    print(f"{len(SAMPLES) - len(bad)}/{len(SAMPLES)} samples ok, {len(EXTS)} plain + {len(KW_EXTS)} keyword-gated extensions")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        test()
    arg = lambda i: int(sys.argv[i]) if len(sys.argv) > i and sys.argv[i] else 0
    scan(sys.argv[1], arg(2), arg(3) or 1, sys.argv[4] if len(sys.argv) > 4 else "0")
