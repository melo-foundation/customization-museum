"""Themes for music players running Rockbox, from themes.rockbox.org (one listing page per player)."""
import html, re
from lib import get

BASE = "https://themes.rockbox.org/"
HEAD = re.compile(r'<th align="center"[^>]*><a href="index\.php\?themeid=(\d+)&amp;target=[^"]*">(.*?)</a>', re.S)
CELL = re.compile(r'<td>\s*<p align="center">\s*<a href="index\.php\?themeid=(\d+)&amp;target=([^"]*)"><img src="([^"]*)"(.*?)</td>', re.S)


def field(cell, name):
    m = re.search(r"<strong>%s:?\s*</strong>:?\s*(?:<br\s*/?>)?\s*(.*?)<br" % name, cell, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).replace("\xa0", " ").strip() if m else ""


def parse(page, target, label, items):
    names = {tid: html.unescape(re.sub(r"<[^>]+>", "", n)).strip() for tid, n in HEAD.findall(page)}
    for tid, _t, img, rest in CELL.findall(page):
        it = items.get(tid)
        if it is None:
            date = field(rest, "Submitted")[:10]
            it = items[tid] = dict(
                app="Rockbox", id=f"rockbox-{tid}", title=names.get(tid) or f"Theme {tid}",
                date=date if re.match(r"\d{4}-\d\d-\d\d$", date) else "",
                page=f"{BASE}index.php?themeid={tid}&target={target}", preview=BASE + img if img else None,
                download=f"{BASE}download.php?themeid={tid}", tags=["Themes"], extra={})
            who = field(rest, "Submitter")
            if who:
                it["extra"]["Author"] = who
            desc = field(rest, "Description")
            if desc:
                it["description"] = desc[:2000]
        players = it["extra"].setdefault("Players", [])
        if label not in players:
            players.append(label)


def scrape():
    front = get(BASE + "index.php")
    targets = list(dict.fromkeys(re.findall(r'index\.php\?target=([a-z0-9_]+)', front)))
    labels = dict(re.findall(r"<option value='([a-z0-9_]+)'[^>]*>([^<]+)</option>", front))
    items = {}
    for t in targets:
        try:
            page = get(f"{BASE}index.php?target={t}", timeout=180)
        except RuntimeError as e:
            print("rockbox:", e)
            continue
        m = re.search(r"<h1>Themes for (.*?)</h1>", page or "")
        parse(page or "", t, html.unescape(m.group(1)) if m else labels.get(t, t), items)
    out = []
    for it in sorted(items.values(), key=lambda i: int(i["id"].split("-")[1])):
        it["extra"]["Players"] = ", ".join(it["extra"]["Players"])
        out.append(it)
    print("rockbox:", len(targets), "players,", len(out), "themes")
    return out
