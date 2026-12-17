"""BS.Player skins from bsplayer.com's own skin gallery (about 900, ids up to ~920)."""
import html, re
from lib import get, pmap

BASE = "https://www.bsplayer.com"
LIST = BASE + "/bsplayer-english/skin/all-g3-o{}.html?"
LINK = re.compile(r'/bsplayer-english/skin/all-g3/([a-z0-9-]*)-s(\d+)\.html')


def text(s):
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return "\n".join(l.strip() for l in s.splitlines() if l.strip())


def parse(page, sid, url):
    t = re.search(r'class="skin_mdlbg_pd">\s*<h5>(.*?)</h5>', page, re.S)
    if not t:
        return None
    author = re.search(r"created by:\s*<b>(.*?)</b>", page, re.S)
    big = re.search(r'href="(/media/skins/%s/[^"]+)"[^>]*rel="lightbox' % sid, page)
    small = re.search(r'src="(/media/skins/%s/[^"]+)"' % sid, page)
    desc = re.search(r'skin_mdl_box_lnhght">(.*?)</div>', page, re.S)
    date = re.search(r"(\d{4}-\d\d-\d\d)", desc.group(1) if desc else "") or re.search(r"[Aa]dded[^<]{0,20}?(\d{4}-\d\d-\d\d)", page)
    prev = big or small
    item = dict(
        app="BS.Player", id=f"bsplayer-{sid}", title=html.unescape(t.group(1)).strip(), date=date.group(1) if date else "",
        page=url, preview=BASE + prev.group(1).replace(" ", "%20") if prev else None,
        download=f"{BASE}/bsplayer-english/skin.html?cmd=download-skin&id={sid}", tags=["Skins"])
    if author and text(author.group(1)):
        item["extra"] = {"Author": text(author.group(1))}
    if desc and text(desc.group(1)):
        item["description"] = text(desc.group(1))[:2000]
    return item


def scrape():
    ids = {}
    for off in range(0, 20000, 20):
        try:
            page = get(LIST.format(off))
        except RuntimeError as e:
            print("bsplayer:", e)
            break
        new = [(slug, sid) for slug, sid in LINK.findall(page or "") if sid not in ids]
        if not new:
            break
        ids.update((sid, slug) for slug, sid in new)
    print("bsplayer:", len(ids), "skins listed")

    def one(kv):
        sid, slug = kv
        url = f"{BASE}/bsplayer-english/skin/all-g3/{slug}-s{sid}.html"
        try:
            return parse(get(url) or "", sid, url)
        except RuntimeError as e:
            print("bsplayer:", e)
    return sorted((i for i in pmap(one, ids.items(), 4) if i), key=lambda i: int(i["id"].split("-")[1]))
