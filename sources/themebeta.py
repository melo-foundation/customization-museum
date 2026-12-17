"""Chrome themes (.crx) on themebeta.com, from the files the Common Crawl scan found there
(candidates/ccscan/urls.tsv.gz). The site's own pages start downloads from script, so they name no file."""
import datetime, gzip, os, re, urllib.parse
from lib import ROOT

LIST = os.path.join(ROOT, "candidates", "ccscan", "urls.tsv.gz")


def title(name):
    stem = urllib.parse.unquote(name).rsplit(".", 1)[0]
    if re.fullmatch(r"(theme)?\d{6,}|[0-9a-f]{16,}", stem, re.I):
        return ""
    stem = re.sub(r"[_]+", " ", stem).strip(" -.")
    return stem


def date(path, name):
    m = re.search(r"/(20\d\d)(\d\d)/(\d\d)/", path) or re.search(r"/(20\d\d)/(\d\d)/(\d\d)/", path)
    if m:
        return "-".join(m.groups())
    m = re.search(r"(1[2-6]\d{8})", name)
    if m:
        return datetime.datetime.utcfromtimestamp(int(m.group(1))).strftime("%Y-%m-%d")
    return ""


def scrape():
    rows = {}
    with gzip.open(LIST, "rt", encoding="utf-8") as f:
        for line in f:
            ext, host, url, status, *_ = line.rstrip("\n").split("\t")
            if ext != "crx" or not re.search(r"(^|\.)themebeta\.com$", host) or status != "200":
                continue
            path = urllib.parse.urlsplit(url).path
            key = path.lower()
            if key not in rows or url.startswith("https"):
                rows[key] = url
    out, used = [], set()
    for key, url in sorted(rows.items()):
        path = urllib.parse.urlsplit(url).path
        name = path.rsplit("/", 1)[-1]
        d = date(path, name)
        t = title(name) or (f"Chrome theme, {d}" if d else "Chrome theme")
        slug = re.sub(r"[^a-z0-9]+", "-", key).strip("-")[-80:]
        while slug in used:
            slug += "-x"
        used.add(slug)
        out.append(dict(app="Google Chrome", id=f"themebeta-{slug}", title=t, date=d, page=url, preview=None,
                        download=url, tags=["Themes"], extra={"Found in": "Common Crawl"}))
    print("themebeta:", len(out), "themes")
    return out
