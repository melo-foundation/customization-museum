"""Read deviantART's category path from Common Crawl WARC records.

  python3 ccfetch.py LIST OUT.jsonl.gz [--shard I/N] [--budget SECONDS] [--workers 6] [--resume PREV.jsonl.gz]
LIST: tsv id, crawl, status, warc_filename, offset, length, slugmatch, url (ccmerge.py output).
Only the first HEAD bytes of each gzip member are requested (the category data sits in the first third
of the page); records without a category are re-read in full. Output rows are flushed as they
complete, so a killed job leaves a usable partial file.
"""
import argparse, gzip, json, re, sys, threading, time, urllib.error, urllib.request, zlib, html
from concurrent.futures import ThreadPoolExecutor

BASE = "https://data.commoncrawl.org/"
UA = "customization-museum/0.1 (+https://github.com/melo-foundation/customization-museum)"
HEAD = 24000
CATPATH = re.compile(r'"catpath":"([^"]*)"')
CATTITLES = re.compile(r'"catpath_titles":"([^"]*)"')
TARGET_C = re.compile(r'setTargeting\("Category",\s*"([^"]*)"\)')
TARGET_S = re.compile(r'setTargeting\("SubCat",\s*\[([^\]]*)\]\)')
OGT = re.compile(r'<meta property="og:title" content="([^"]*)"')
TITLE = re.compile(r"<title>(.*?)</title>", re.S)
SUB = re.compile(r'Submitted on</dt><dd><span[^>]*ts="(\d+)"')
APPURL = re.compile(r'DeviantArt://deviation/([0-9A-Fa-f-]{36})')
OGI = re.compile(r'<meta property="og:image" content="([^"]*)"')
OGD = re.compile(r'<meta property="og:description" content="([^"]*)"')
WDATE = re.compile(r"WARC-Date: (\S+)")


def rng(wf, off, n):
    for a in range(6):
        try:
            rq = urllib.request.Request(BASE + wf, headers={"User-Agent": UA, "Range": f"bytes={off}-{off + n - 1}"})
            with urllib.request.urlopen(rq, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            time.sleep(min(60, 3 * 2 ** a))
        except Exception:
            time.sleep(min(60, 3 * 2 ** a))
    return None


def inflate(b):
    d = zlib.decompressobj(31)
    try:
        return d.decompress(b).decode("utf-8", "replace")
    except Exception:
        return None


def parse(t):
    r = {}
    m = CATPATH.search(t)
    if m:
        r["cat"] = m.group(1).replace("\\/", "/")
        m2 = CATTITLES.search(t)
        if m2:
            r["catt"] = m2.group(1).replace("\\/", "/")
    c, s = TARGET_C.search(t), TARGET_S.search(t)
    if c:
        r["tc"] = c.group(1)
    if s:
        r["ts"] = re.findall(r'"([^"]*)"', s.group(1))
    m = OGT.search(t)
    if m:
        r["title"] = html.unescape(m.group(1))
    else:
        m = TITLE.search(t)
        if m:
            r["title"] = re.sub(r" (by .+ )?on DeviantArt$", "", html.unescape(m.group(1)), flags=re.I)
    m = APPURL.search(t)
    if m:
        r["uuid"] = m.group(1).upper()
    m = OGI.search(t)
    if m:
        r["img"] = html.unescape(m.group(1))
    m = OGD.search(t)
    if m:
        r["desc"] = html.unescape(m.group(1))
    m = SUB.search(t)
    if m:
        r["sub"] = int(m.group(1))
    m = WDATE.search(t)
    if m:
        r["cap"] = m.group(1)[:10]
    return r


def one(row):
    i, crawl, st, wf, off, ln, sm, url = row
    off, ln = int(off), int(ln)
    out = {"id": int(i), "url": url}
    for n in (min(HEAD, ln), ln):
        b = rng(wf, off, n)
        if not b:
            out["err"] = "fetch"
            continue
        t = inflate(b)
        if not t:
            out["err"] = "gunzip"
            continue
        out.pop("err", None)
        p = parse(t)
        if "cat" in p or "ts" in p or n == ln:
            out.update(p)
            break
        out.update(p)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("list"); ap.add_argument("out")
    ap.add_argument("--shard", default="0/1"); ap.add_argument("--budget", type=int, default=19000)
    ap.add_argument("--workers", type=int, default=6); ap.add_argument("--resume")
    a = ap.parse_args()
    si, sn = map(int, a.shard.split("/"))
    done = set()
    if a.resume:
        try:
            for l in gzip.open(a.resume, "rt"):
                done.add(json.loads(l)["id"])
        except Exception as e:
            print("resume read failed", e)
    rows = [l.rstrip("\n").split("\t") for l in gzip.open(a.list, "rt")] if a.list.endswith(".gz") else [l.rstrip("\n").split("\t") for l in open(a.list)]
    rows = [r for k, r in enumerate(rows) if k % sn == si and int(r[0]) not in done]
    print(f"shard {a.shard}: {len(rows)} to fetch, {len(done)} already done", flush=True)
    t0, lock, n = time.time(), threading.Lock(), [0]
    # sort by warc file so neighbouring requests hit the same object
    rows.sort(key=lambda r: (r[3], int(r[4])))
    f = gzip.open(a.out, "at")

    def work(r):
        if time.time() - t0 > a.budget:
            return
        o = one(r)
        with lock:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
            n[0] += 1
            if n[0] % 2000 == 0:
                f.flush(); print(f"{n[0]}/{len(rows)} {time.time() - t0:.0f}s", flush=True)
    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(work, rows))
    f.close()
    print(f"wrote {n[0]} of {len(rows)} in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
