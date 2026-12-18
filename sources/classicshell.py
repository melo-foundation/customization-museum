"""Custom Start buttons shared on the Classic Shell forum's Start Buttons board (f=18, ~510 topics, 2012-2018):
Windows XP flags (Luna, Royale, Olive, Silver, Classic), 9x/2000 logos, Vista/7 orbs and many fan-made ones, each a
32-bit PNG or BMP image strip for Classic Shell / Open-Shell's custom Start button.

The live forum (read-only since Dec 2017) answers scripts with a "One moment, please..." bot check, so this reads the
HTTrack copy of the site made in June 2018 and kept on GitHub Pages (coddec.github.io/Classic-Shell), which holds the
topic pages and the attached files. One entry per attached file; repeats (the compilation topics re-post earlier
buttons) are folded into the first upload of the same name and size."""
import html, re, urllib.parse
from lib import get, pmap

MIRROR = "https://coddec.github.io/Classic-Shell/www.classicshell.net/forum/"
LIVE = "https://classicshell.net/forum/"
FORUM = 18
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


def forum_pages():
    """Every listing page of the board (the copy's file names carry a hash, so follow the page links)."""
    seen, todo = set(), [MIRROR + "viewforuma213.html?f=18"]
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
        todo += [l for l in links(p, u, r"viewforum[^\"]*\?f=18(&|&amp;)start=\d+$") if l not in seen]
    return pages


def topic_urls(pages):
    out = {}
    for u, p in pages:
        for l in links(p, u, r"viewtopic[^\"]*\?f=18(&|&amp;)t=\d+$"):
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
        mirror = absolute(url, href).split("?")[0] if local and ext != "php" else None
        prev = found.get(aid)
        if not prev or (not prev[1] and name):
            found[aid] = (aid, name or (prev[1] if prev else ""), ext, size.group(1) if size else (prev[3] if prev else ""), mirror or (prev[4] if prev else None))
    return list(found.values())


def topic(item):
    t, url = item
    first = get(url)
    if not first:
        return []
    title = re.search(r"View topic - (.*?)</title>", first, re.S)
    title = text(title.group(1)) if title else f"Topic {t}"
    pages = [(url, first)] + [(u, get(u)) for u in links(first, url, r"viewtopic[^\"]*\?f=18(&|&amp;)t=%d(&|&amp;)start=\d+$" % t)]
    out = []
    if NSFW.search(title):
        return out
    for purl, page in pages:
        for pid, author, date, body in posts(page or ""):
            for aid, name, ext, size, mirror in attachments(body, purl):
                k = kib(size)
                stem, _, fext = name.rpartition(".")
                fext = (fext if stem else ext).lower()
                if fext in SHOTS or fext in IMG and k and k > MAX_IMAGE_KIB:
                    continue
                out.append(dict(t=t, topic=title, post=pid, author=author, date=date, aid=aid, name=stem or name,
                                ext=fext, size=size, mirror=mirror, kib=k, mirror_page=purl))
    return out


GENERIC = re.compile(r"^(images?|untitled|download|donwload|exmp|example|sample|button|buttons|start|output.*|capture|screenshot|"
                     r"unbenannt|new|test|preview|\d+|\d+x\d+|.{1,3})$", re.I)


def generic(name):
    """File names that say nothing about the button: placeholders, numbers and image-host ids ("EnMCjX5a")."""
    random_id = " " not in name and 5 <= len(name) <= 12 and re.search(r"\d", name) and re.search(r"[a-z][A-Z]|[A-Z][a-z]*[A-Z]", name)
    return not name or bool(GENERIC.match(name)) or bool(random_id)


def scrape():
    pages = forum_pages()
    topics = {t: u for t, u in topic_urls(pages).items() if t not in SKIP_TOPICS}
    print("classicshell:", len(pages), "listing pages,", len(topics), "topics")
    files = [f for group in pmap(topic, sorted(topics.items()), 4) for f in group]
    print("classicshell:", len(files), "attached files")
    # the compilation topics re-post buttons from earlier topics: keep the first upload of each name + size
    first = {}
    for f in sorted(files, key=lambda f: f["aid"]):
        first.setdefault((f["name"].lower(), f["size"]), f)
    out = []
    for f in sorted(first.values(), key=lambda f: f["aid"]):
        live = f"{LIVE}download/file.php?id={f['aid']}"
        image = f["ext"] in IMG
        title = re.sub(r"[_]+", " ", f["name"]).strip()
        if generic(title):
            title = f"{f['topic']} ({title})" if title else f["topic"]
        extra = {"Topic": f["topic"], "Forum file": live, "Copy of page": f["mirror_page"]}
        if f["author"]:
            extra["Author"] = f["author"]
        if f["size"]:
            extra["Size"] = f["size"]
        out.append(dict(
            app="Start menu buttons", id=f"classicshell-{f['aid']}", title=title, date=f["date"],
            page=f"{LIVE}viewtopic.php?f={FORUM}&t={f['t']}&p={f['post']}#p{f['post']}",
            # the GitHub Pages copy hands over the file itself; the live forum's link sits behind a bot check
            download=f["mirror"] or live, preview=f["mirror"] if image and f["mirror"] else None,
            tags=["Classic Shell", "Start Menu Buttons"], extra=extra))
    return out
