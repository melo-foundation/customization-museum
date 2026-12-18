"""Files shared on the Classic Shell forum's User Content boards (2012-2018):
- Start Buttons (f=18, ~500 topics): Windows XP flags (Luna, Royale, Olive, Silver, Classic), 9x/2000 logos, Vista/7
  orbs and many fan-made ones, each a 32-bit PNG or BMP image strip for Classic Shell / Open-Shell's custom Start button;
- Start Menu Skins (f=17, ~220 topics): .skin / .skin7 menu skins, mostly zipped, with a screenshot from the same post;
- Taskbar Skins (f=21, ~20 topics): taskbar textures and packs.

The live forum (read-only for new members since Dec 2017, with posts until 2025) answers scripts with a "One moment,
please..." bot check, so this reads the HTTrack copy of the site made in June 2018 and kept on GitHub Pages
(coddec.github.io/Classic-Shell), which holds the topic pages and the attached files, and then the Wayback Machine's
captures of the live board listings and topics for what was posted after that copy. One entry per attached file; repeats (the compilation topics re-post earlier
buttons) are folded into the first upload of the same name and size."""
import gzip, hashlib, html, os, re, time, urllib.error, urllib.parse, urllib.request
from lib import CACHE, UA, get, load, pmap

MIRROR = "https://coddec.github.io/Classic-Shell/www.classicshell.net/forum/"
LIVE = "https://classicshell.net/forum/"
# board: (first listing page in the copy, app, tags)
BOARDS = {18: ("viewforuma213.html?f=18", "Start menu buttons", ["Classic Shell", "Start Menu Buttons"]),
          17: ("viewforumd9f2.html?f=17", "Classic Shell", ["Classic Shell", "Skins", "Start Menu Skins"]),
          21: ("viewforum8b80.html?f=21", "Classic Shell", ["Classic Shell", "Skins", "Taskbar Skins"])}
ARCHIVES = {"zip", "7z", "rar", "skin", "skin7", "cab"}
# announcements and site topics on the board that aren't Start buttons
SKIP_TOPICS = {8580, 8147, 2742, 2399, 2056, 1568}
IMG = {"png", "bmp", "gif", "ico"}
SHOTS = {"jpg", "jpeg"}  # Classic Shell buttons need transparency (32-bit PNG/BMP); JPEGs on the board are screenshots
NSFW = re.compile(r"not safe for work|nsfw|adult content", re.I)
MAX_IMAGE_KIB = 300  # bigger pictures are screenshots of a setup, not buttons
HREF = re.compile(r'(?:href|src)\s*=\s*"([^"]+)"', re.I)
FILE = re.compile(r'(?:^|/)download/file(?:[0-9a-f]{4})?(?:-\d+)?\.(\w+)\?(?:[^"]*&)?id=(\d+)', re.I)
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def text(s):
    s = re.sub(r"<br\s*/?>", "\n", s or "", flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return "\n".join(l.strip() for l in s.splitlines() if l.strip())


def absolute(base, href):
    return urllib.parse.urljoin(base, html.unescape(href))


def kib(size):
    m = re.match(r"([\d.,]+)\s*(Bytes|KiB|MiB)", size or "", re.I)
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    return n / 1024 if m.group(2).lower() == "bytes" else n * 1024 if m.group(2).lower() == "mib" else n


def date_of(s):
    m = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w* (\d{1,2}), (\d{4})", s or "")
    return f"{m.group(3)}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}" if m else ""


def links(page, url, pattern):
    out = []
    for h in HREF.findall(page):
        if re.search(pattern, h) and "view=" not in h and "mode=" not in h:
            a = absolute(url, h).split("#")[0]
            if a.startswith(MIRROR) and a not in out:
                out.append(a)
    return out


def forum_pages(f):
    """Every listing page of a board (the copy's file names carry a hash, so follow the page links)."""
    seen, todo = set(), [MIRROR + BOARDS[f][0]]
    pages = []
    while todo:
        u = todo.pop()
        if u in seen:
            continue
        seen.add(u)
        p = get(u)
        if not p:
            continue
        pages.append((u, p))
        todo += [l for l in links(p, u, r"viewforum[^\"]*\?f=%d(&|&amp;)start=\d+$" % f) if l not in seen]
    return pages


def topic_urls(pages, f):
    out = {}
    for u, p in pages:
        for l in links(p, u, r"viewtopic[^\"]*\?f=%d(&|&amp;)t=\d+$" % f):
            t = int(re.search(r"[?&]t=(\d+)", l).group(1))
            out.setdefault(t, l)
    return out


def posts(page):
    """[(post id, author, date, html)] in page order."""
    parts = re.split(r'<a name="p(\d+)"\s*>\s*</a>', page)
    out = []
    for i in range(1, len(parts) - 1, 2):
        body = parts[i + 1]
        author = re.search(r'class="postauthor"[^>]*>(.*?)</b>', body, re.S)
        posted = re.search(r"<b>Posted:</b>\s*([^<&]+)", body)
        out.append((int(parts[i]), text(author.group(1)) if author else "", date_of(posted.group(1) if posted else ""), body))
    return out


def attachments(body, url):
    """[(attach id, name, ext, size text, mirror url or None)] for files attached to one post."""
    found = {}
    for m in re.finditer(r'<(?:img|a)\b[^>]*?(?:src|href)\s*="([^"]*download/file[^"]*)"[^>]*>(.*?)(?=<(?:img|a)\b[^>]*?(?:src|href)\s*="[^"]*download/file|</table>|$)',
                         body, re.S | re.I):
        href = html.unescape(m.group(1))
        if "avatar=" in href:
            continue
        f = FILE.search(href)
        if not f:
            continue
        ext, aid = f.group(1).lower(), int(f.group(2))
        if "&t=1" in href or "&mode=view" in href:
            href = re.sub(r"&(t=1|mode=view)", "", href)
        tag = m.group(0)
        alt = re.search(r'alt="([^"]*)"', tag)
        after = text(m.group(2))
        # the file name sits in the caption under the picture ("Name.png [ 12 KiB | Viewed ... ]"); the alt text is the
        # poster's comment on the file when they wrote one
        caption = re.sub(r"\s*\[.*$", "", after.split("\n")[0]).strip() if after else ""
        alt = html.unescape(alt.group(1)).strip() if alt else ""
        name = caption if re.search(r"\.\w{2,4}$", caption) else alt or caption
        size = re.search(r"\[\s*([\d.,]+\s*(?:Bytes|KiB|MiB))", m.group(2))
        local = href.startswith("download/") or "coddec.github.io" in href or not href.startswith("http")
        # the copy saved files that weren't pictures under a .php name, but with the file's own bytes
        mirror = absolute(url, href).split("?")[0] if local and url.startswith(MIRROR) else None
        prev = found.get(aid)
        if not prev or (not prev[1] and name):
            found[aid] = (aid, name or (prev[1] if prev else ""), ext, size.group(1) if size else (prev[3] if prev else ""), mirror or (prev[4] if prev else None))
    return list(found.values())


def topic(item):
    f, t, url = item
    first = get(url)
    if not first:
        return []
    title = re.search(r"View topic - (.*?)</title>", first, re.S)
    title = text(title.group(1)) if title else f"Topic {t}"
    pages = [(url, first)] + [(u, get(u)) for u in links(first, url, r"viewtopic[^\"]*\?f=%d(&|&amp;)t=%d(&|&amp;)start=\d+$" % (f, t))]
    return parse(f, t, title, pages)


def parse(f, t, title, pages, after=""):
    """Attached files of a topic's pages [(page url, html)], from posts dated after `after`."""
    out = []
    if NSFW.search(title):
        return out
    for purl, page in pages:
        for pid, author, date, body in posts(page or ""):
            if after and date <= after:
                continue
            for aid, name, ext, size, mirror in attachments(body, purl):
                stem, _, fext = name.rpartition(".")
                out.append(dict(f=f, t=t, topic=title, post=pid, author=author, date=date, aid=aid, name=stem or name,
                                ext=(fext if stem else ext).lower(), size=size, mirror=mirror, kib=kib(size), mirror_page=purl))
    return out


# ---- after the copy: the Wayback Machine's captures of the live forum ----
COPY_DATE = "2018-06-08"  # the copy's newest posts are from May 2018
WB = "https://web.archive.org/web/"
CDX = "https://web.archive.org/cdx/search/cdx?fl=timestamp,original&filter=statuscode:200&collapse=urlkey&matchType=prefix&url="
PER_TOPIC = 6  # captures read at most per topic, newest first
_last = [0.0]


def wb_get(url, cache=True):
    """A Wayback page or CDX answer (raw captures can come gzipped), politely spaced; None when it can't be had.
    Wayback refuses connections for a while from a client that asks more than about 15 times a minute, so this keeps
    to one request every 5 seconds and waits a minute after a refusal."""
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest())
    if cache and os.path.exists(path):
        return open(path, encoding="utf-8").read()
    for attempt in range(4):
        wait = _last[0] + 5.0 - time.time()
        _last[0] = time.time() + max(wait, 0)
        if wait > 0:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=90) as r:
                data = r.read()
            if data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            text = data.decode("utf-8", "replace")
            os.makedirs(CACHE, exist_ok=True)
            open(path, "w", encoding="utf-8").write(text)
            return text
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):
                return None
            time.sleep(30 * (attempt + 1))
        except Exception:
            time.sleep(60 * (attempt + 1))
    print("classicshell: gave up on", url)
    # a fresh answer was wanted (a CDX list) but an older one beats none
    return open(path, encoding="utf-8").read() if os.path.exists(path) else None


def cdx(path, since=""):
    q = CDX + urllib.parse.quote("classicshell.net/forum/" + path, safe="") + (f"&from={since}" if since else "")
    t = wb_get(q, cache=False) or ""
    return [l.split(" ", 1) for l in t.splitlines() if " " in l]


def arg(url, k):
    m = re.search(r"[?&;]%s=(\d+)" % k, html.unescape(url).replace("&amp", "&"))
    return int(m.group(1)) if m else None


def later_topics():
    """{board: {topic: last post date}} for topics whose last post came after the copy, from captured listings."""
    newest = {}
    for ts, orig in cdx("viewforum.php", COPY_DATE.replace("-", "")):
        f, start = arg(orig, "f"), arg(orig, "start") or 0
        if f in BOARDS and ts > newest.get((f, start), ("",))[0]:
            newest[(f, start)] = (ts, orig)
    out = {f: {} for f in BOARDS}
    for (f, start), (ts, orig) in sorted(newest.items()):
        page = wb_get(f"{WB}{ts}id_/{orig}") or ""
        for row in re.split(r"<tr\b", page):
            m = re.search(r'class="topictitle"[^>]*href="([^"]+)"|href="([^"]+)"[^>]*class="topictitle"', row)
            if not m:
                continue
            t = arg(m.group(1) or m.group(2), "t")
            dates = sorted(date_of(d.group(0)) for d in re.finditer(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w* \d{1,2}, \d{4}", text(row)))
            if t and dates and dates[-1] > COPY_DATE and t not in SKIP_TOPICS:
                out[f][t] = max(out[f].get(t, ""), dates[-1])
    return out


def wayback(seen):
    """Attached files posted after the copy, read from captured topic pages; `seen` holds attachment ids already had."""
    topics = later_topics()
    print("classicshell: topics with posts after the copy:", {f: len(v) for f, v in topics.items()}, flush=True)
    board = {t: f for f, ts in topics.items() for t in ts}
    caps = {}
    for ts, orig in cdx("viewtopic.php", COPY_DATE.replace("-", "")):
        t = arg(orig, "t")
        if t in board and arg(orig, "f") in (None, board[t]) and "view=" not in orig and "mode=" not in orig:
            key = (t, arg(orig, "start"), arg(orig, "p"))
            if ts > caps.get(key, ("",))[0]:
                caps[key] = (ts, orig)
    # Wayback's file list sometimes times out: keep the captures found by earlier runs
    files = {int(e["id"].split("-")[1]): e["download"] for e in load("classicshell.json") or []
             if e["download"].startswith(WB)}
    for ts, orig in cdx("download/file.php"):
        aid = arg(orig, "id")
        if aid and "avatar" not in orig and ("&t=" not in orig and "mode=" not in orig or aid not in files):
            files[aid] = f"{WB}{ts}id_/{orig}"
    out = []
    for i, t in enumerate(sorted(board)):
        if i % 10 == 0:
            print(f"classicshell: topic {i} of {len(board)}", flush=True)
        f = board[t]
        # whole topic pages first (one per start), then links to single posts, newest first
        mine = sorted(((k[2] is None, v) for k, v in caps.items() if k[0] == t), reverse=True)[:PER_TOPIC]
        mine = [v for _, v in mine]
        pages = [(f"{WB}{ts}/{orig}", wb_get(f"{WB}{ts}id_/{orig}")) for ts, orig in mine]
        pages = [(u, p) for u, p in pages if p]
        title = next((text(m.group(1)) for _, p in pages for m in [re.search(r"View topic - (.*?)</title>", p, re.S)] if m), f"Topic {t}")
        for a in parse(f, t, title, pages, COPY_DATE):
            if a["aid"] in seen:
                continue
            seen.add(a["aid"])
            a["wayback"] = files.get(a["aid"])
            out.append(a)
    print("classicshell:", len(out), "files posted after the copy,", sum(1 for a in out if a["wayback"]), "of them saved by Wayback")
    return out


def wanted(a):
    """Is this attached file an item of its board (not a screenshot of a setup)?"""
    if a["f"] == 18 or a["f"] == 21 and a["ext"] in IMG:
        # Start buttons and taskbar textures are small 32-bit PNG/BMP pictures; JPEGs and big pictures are screenshots
        return a["ext"] in ARCHIVES or a["ext"] in IMG and not (a["kib"] and a["kib"] > MAX_IMAGE_KIB)
    return a["ext"] in ARCHIVES


GENERIC = re.compile(r"^(images?|untitled|download|donwload|exmp|example|sample|button|buttons|start|output.*|capture|screenshot|"
                     r"unbenannt|new|test|preview|\d+|\d+x\d+|.{1,3})$", re.I)


def generic(name):
    """File names that say nothing about the button: placeholders, numbers and image-host ids ("EnMCjX5a")."""
    random_id = " " not in name and 5 <= len(name) <= 12 and re.search(r"\d", name) and re.search(r"[a-z][A-Z]|[A-Z][a-z]*[A-Z]", name)
    return not name or bool(GENERIC.match(name)) or bool(random_id)


def scrape():
    files = []
    for f in BOARDS:
        pages = forum_pages(f)
        topics = [(f, t, u) for t, u in sorted(topic_urls(pages, f).items()) if t not in SKIP_TOPICS]
        print(f"classicshell f={f}:", len(pages), "listing pages,", len(topics), "topics", flush=True)
        files += [a for group in pmap(topic, topics, 4) for a in group]
    later = wayback({a["aid"] for a in files})
    files += later
    # a skin's screenshot is a picture posted with it
    shots = {}
    for a in files:
        if a["ext"] in IMG | SHOTS and (a["mirror"] or a.get("wayback")):
            shots.setdefault(a["post"], a["mirror"] or a["wayback"])
    files = [a for a in files if wanted(a)]
    print("classicshell:", len(files), "attached files")
    # compilation topics re-post files from earlier topics: keep the first upload of each name + size
    first = {}
    for a in sorted(files, key=lambda a: a["aid"]):
        first.setdefault((a["name"].lower(), a["size"]), a)
    out = []
    for a in sorted(first.values(), key=lambda a: a["aid"]):
        live = f"{LIVE}download/file.php?id={a['aid']}"
        image = a["ext"] in IMG
        title = re.sub(r"[_]+", " ", urllib.parse.unquote(a["name"])).strip()
        if generic(title):
            title = f"{a['topic']} ({title})" if title else a["topic"]
        extra = {"Topic": a["topic"], "Forum file": live, "Copy of page": a["mirror_page"]}
        if a["author"]:
            extra["Author"] = a["author"]
        if a["size"]:
            extra["Size"] = a["size"]
        if not image:
            extra["File"] = f"{a['name']}.{a['ext']}"
        _, app, tags = BOARDS[a["f"]]
        out.append(dict(
            app=app, id=f"classicshell-{a['aid']}", title=title, date=a["date"],
            page=f"{LIVE}viewtopic.php?f={a['f']}&t={a['t']}&p={a['post']}#p{a['post']}",
            # the GitHub Pages copy hands over the file itself; the live forum's link sits behind a bot check
            # Wayback's capture of the live forum's file when the copy is too old to hold it
            download=a["mirror"] or a.get("wayback") or live,
            preview=(a["mirror"] or a.get("wayback")) if image else shots.get(a["post"]),
            tags=tags, extra=extra))
    if not later:
        # Wayback's lists failed this run: keep what earlier runs found after the copy rather than drop it
        have = {e["id"] for e in out}
        kept = [e for e in load("classicshell.json") or [] if e["extra"].get("Copy of page", "").startswith(WB) and e["id"] not in have]
        print("classicshell: Wayback gave nothing this time; kept", len(kept), "earlier finds")
        out += kept
    return out
