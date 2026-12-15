"""Find the real files (zips, msstyles, wsz...) behind the museum's deviantART entries. Changes nothing.

  python3 da_files.py sample OUT.json [N_PER_GROUP] [PROBE]   # test on a seeded sample (SHARDS/SHARD env split it)
  python3 da_files.py index OUT.json [BUDGET_S]                # whole museum: list captured download links once, check hits
  python3 da_files.py find OUT.json [START] [COUNT]            # every deviantART entry (or a slice), one by one

For each deviation it looks, in this order:
  1. Wayback captures of its download link, www.deviantart.com/download/<numeric id>/... (any token or file name).
     A captured redirect is followed to the file host it pointed at (fcNN.deviantart.net/fsNN/f/..., origNN, wixmp)
     and that url is looked up too.
  2. The download link written in an archived copy of the deviation page, then the same lookups.
  3. With DA_CLIENT_ID / DA_CLIENT_SECRET: whether the deviation is still up and downloadable (official API), and,
     for at most PROBE deviations, whether the API's download endpoint hands out the file to an app with no user.
Every file found is fetched once to check it is a real archive or program file (first bytes, size, sha256);
nothing is kept. archive.org's CDX limit (about 60 a minute per IP) is respected with archive.cdx_call.
"""
import hashlib, json, os, random, re, sys, time, urllib.error, urllib.parse, urllib.request
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import archive
from lib import UA

WB = "https://web.archive.org"
CAP = 64 * 1024 * 1024  # larger files are checked from their first 64 MB
STATS = Counter()
NUM = re.compile(r"-(\d+)(?:[/?#].*)?$")
UUID = re.compile(r"^da-([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})$")
DLHREF = re.compile(r"""https?:(?://|\\/\\/)(?:www\.)?deviantart\.com(?:/|\\/)download(?:/|\\/)\d+(?:/|\\/)[^"'\s<>\\]*""")
FILEHREF = re.compile(r"""https?:(?://|\\/\\/)(?:fc|orig|img)\d+\.deviantart\.(?:net|com)(?:/|\\/)[^"'\s<>]+?\.(?:zip|rar|7z|msstyles|wsz|wal|wmz|sgf|exe|cab|plsk|theme|themepack|deskthemepack|curxptheme|ani|cur|ico|icl|ip|dll|tar\.gz|tgz|gz|bz2|xz)\b""", re.I)
MAGIC = [(b"PK\x03\x04", "zip"), (b"PK\x05\x06", "zip"), (b"Rar!", "rar"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"MZ", "exe/dll/msstyles"),
         (b"MSCF", "cab"), (b"\x1f\x8b", "gzip"), (b"BZh", "bzip2"), (b"\xfd7zXZ", "xz"), (b"RIFF", "riff (ani)"),
         (b"\x00\x00\x02\x00", "cur"), (b"\x00\x00\x01\x00", "ico"), (b"\x89PNG", "png"), (b"\xff\xd8\xff", "jpeg"), (b"GIF8", "gif"),
         (b"[Theme]", "theme"), (b"\xef\xbb\xbf[Theme]", "theme"), (b"<", "html/xml")]
_last = [0.0]


def wb_get(url, timeout=60, follow=True, limit=CAP):
    """GET from web.archive.org at most one request per archive.CDX_GAP. Returns (status, headers, body|None, final url)."""
    wait = _last[0] + archive.CDX_GAP - time.time()
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(NoRedirect)
    for attempt in range(3):
        t0 = time.time()
        STATS["replay requests"] += 1
        try:
            with opener.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:
                body = r.read(limit + 1)
                STATS["replay secs"] += time.time() - t0
                return r.status, dict(r.headers), body, r.geturl()
        except urllib.error.HTTPError as e:
            STATS["replay secs"] += time.time() - t0
            if e.code == 429:
                STATS["replay 429"] += 1
                time.sleep(60)
                continue
            if e.code in (502, 503, 504):
                STATS[f"replay {e.code}"] += 1
                time.sleep(10 * 2 ** attempt)
                continue
            return e.code, dict(e.headers or {}), None, url
        except Exception as e:
            STATS["replay secs"] += time.time() - t0
            STATS["replay " + type(e).__name__] += 1
            time.sleep(5 * 2 ** attempt)
    return 0, {}, None, url


def cdx(url, prefix=False, limit=50):
    """[(timestamp, original, status, mime, length)] for 2xx/3xx captures."""
    q = (f"{WB}/cdx/search/cdx?url={urllib.parse.quote(url, safe='')}&output=json&fl=timestamp,original,statuscode,mimetype,length"
         f"&filter=statuscode:[23]..&limit={limit}" + ("&matchType=prefix" if prefix else ""))
    for attempt in range(3):
        t0 = time.time()
        STATS["cdx requests"] += 1
        try:
            with archive.cdx_call(q, 60) as r:
                raw = r.read()
            STATS["cdx secs"] += time.time() - t0
            rows = json.loads(raw) if raw.strip() else []
            return [tuple(x) for x in rows[1:]]
        except json.JSONDecodeError:
            return []
        except Exception as e:
            STATS["cdx secs"] += time.time() - t0
            STATS["cdx " + (f"http {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__)] += 1
            time.sleep(5 * 2 ** attempt)
    return None  # lookup failed (not the same as "no captures")


def kind_of(body):
    for m, k in MAGIC:
        if body.startswith(m):
            return k
    return "unknown"


def is_file(mime, original):
    return not (mime or "").startswith(("text/html", "warc/revisit")) or re.search(r"\.(zip|rar|7z|msstyles|wsz|wal|exe)$", original.split("?")[0], re.I)


def redirect_target(ts, original):
    """Where a captured 3xx pointed, from the Wayback replay's own Location header."""
    st, h, _, _ = wb_get(f"{WB}/web/{ts}id_/{original}", follow=False, limit=0)
    loc = h.get("Location") or h.get("location") or ""
    m = re.match(r"(?:https?://web\.archive\.org)?/web/\d+(?:id_)?/(.+)$", loc)
    return m.group(1) if m else (loc if loc.startswith("http") else None)


def verify(ts, original):
    """Fetch a captured file once. Returns dict(ok, size, sha256, kind, wayback) or dict(ok=False, why)."""
    st, h, body, final = wb_get(f"{WB}/web/{ts}id_/{original}")
    if st != 200 or body is None:
        return {"ok": False, "why": f"http {st}"}
    k = kind_of(body)
    ct = (h.get("Content-Type") or h.get("content-type") or "").split(";")[0]
    if k in ("html/xml", "png", "jpeg", "gif") or ct.startswith("text/html"):
        return {"ok": False, "why": f"not a file ({k}, {ct})", "size": len(body)}
    whole = len(body) <= CAP
    return {"ok": True, "size": len(body) if whole else f">{CAP}", "sha256": hashlib.sha256(body).hexdigest() if whole else None, "kind": k,
            "content_type": ct, "wayback": f"{WB}/web/{ts}id_/{original}"}


def try_capture(rows, depth=0):
    """Best verified file among CDX rows: direct file captures first, then redirects followed one hop."""
    tried = 0
    files = [r for r in rows if r[2].startswith("2") and is_file(r[3], r[1])]
    redirects = [r for r in rows if r[2].startswith("3")]
    for ts, orig, st, mime, ln in sorted(files, key=lambda r: r[0])[:2]:
        v = verify(ts, orig)
        tried += 1
        if v["ok"]:
            return dict(v, via=orig)
    if depth == 0:
        seen = set()
        for ts, orig, st, mime, ln in sorted(redirects, key=lambda r: r[0])[:2]:
            tgt = redirect_target(ts, orig)
            if not tgt or tgt in seen:
                continue
            seen.add(tgt)
            sub = cdx(tgt.split("?")[0], prefix="?" in tgt) or []
            got = try_capture(sub, 1)
            if got:
                return dict(got, redirect_from=orig)
    return None


def page_forms(page):
    """Old and new forms of a deviation page url."""
    u = urllib.parse.urlsplit(page)
    out = {page}
    m = re.match(r"/([^/]+)/art/(.+)$", u.path)
    if u.hostname in ("www.deviantart.com", "deviantart.com") and m:
        out.add(f"http://{m.group(1).lower()}.deviantart.com/art/{m.group(2)}")
    m = re.match(r"([^.]+)\.deviantart\.com$", u.hostname or "")
    if m and m.group(1) != "www":
        out.add(f"https://www.deviantart.com/{m.group(1)}{u.path}")
    return sorted(out)


def links_in_page(page):
    """Download links written in the oldest archived copy of the page (each url form tried once)."""
    found = []
    for form in page_forms(page):
        rows = cdx(form, limit=5) or []
        for ts, orig, st, mime, ln in [r for r in rows if r[2] == "200" and "html" in r[3]][:1]:
            _, _, body, _ = wb_get(f"{WB}/web/{ts}id_/{orig}", limit=3 * 1024 * 1024)
            if not body:
                continue
            t = body.decode("utf-8", "replace")
            for rx in (DLHREF, FILEHREF):
                for m in rx.finditer(t):
                    link = m.group(0).replace("\\/", "/").replace("&amp;", "&")
                    if link not in found:
                        found.append(link)
            if found:
                return found
    return found


def api_state(uuid, probe):
    """Official API: is it up, downloadable, and (if probe) does /deviation/download give an app the file."""
    from sources import deviantart_api as A
    j = A.api(f"/deviation/{uuid}", mature_content="false")
    if "_error" in j or not j.get("deviationid"):
        return {"alive": False, "error": j.get("_error")}
    r = {"alive": True, "downloadable": bool(j.get("is_downloadable")), "filesize": j.get("download_filesize")}
    if probe and r["downloadable"]:
        try:
            rq = urllib.request.Request(f"{A.API}/deviation/download/{uuid}?mature_content=false",
                                        headers={"User-Agent": UA, "Authorization": "Bearer " + A._tok["t"]})
            with urllib.request.urlopen(rq, timeout=60) as resp:
                d = json.load(resp)
        except urllib.error.HTTPError as e:
            d = {"_error": e.code, "body": e.read()[:300].decode("utf-8", "replace")}
        time.sleep(2)
        if "_error" in d or not d.get("src"):
            r["download"] = {"ok": False, "why": f"{d.get('_error')} {d.get('body', '')}"[:300]}
        else:
            src = d["src"]
            try:
                with urllib.request.urlopen(urllib.request.Request(src, headers={"User-Agent": UA}), timeout=120) as resp:
                    body = resp.read(CAP + 1)
                r["download"] = {"ok": True, "host": urllib.parse.urlsplit(src).hostname, "filename": d.get("filename"),
                                 "size": len(body), "api_size": d.get("filesize"), "kind": kind_of(body), "sha256": hashlib.sha256(body).hexdigest()}
            except Exception as e:
                r["download"] = {"ok": False, "why": f"fetch {type(e).__name__}: {str(e)[:120]}", "host": urllib.parse.urlsplit(src).hostname}
    return r


def entries():
    """Every museum entry tied to a deviation: (source file, entry, numeric id, uuid, known download link)."""
    out = []
    for f in sorted(os.listdir(os.path.join(archive.ROOT, "data"))):
        if not f.endswith(".json") or f == archive.STATE:
            continue
        for e in json.load(open(os.path.join(archive.ROOT, "data", f), encoding="utf-8")):
            page, dl = e.get("page") or "", e.get("download") or ""
            da_page = re.search(r"deviantart\.com/(?:[^/]+/)?art/", page)
            da_dl = re.search(r"deviantart\.(?:com|net)/", dl)
            if not (da_page or da_dl):
                continue
            num = None
            if da_page and NUM.search(page):
                num = NUM.search(page).group(1)
            m = re.search(r"deviantart\.com/download/(\d+)", dl)
            num = num or (m.group(1) if m else None)
            m = re.match(r"da-n(\d+)$", e.get("id", ""))
            num = num or (m.group(1) if m else None)
            u = UUID.match(e.get("id", ""))
            out.append(dict(src=f[:-5], id=e.get("id"), title=e.get("title"), app=e.get("app"), page=page if da_page else None,
                            num=num, uuid=u.group(1).upper() if u else None, download=dl if da_dl else None,
                            downloadable=(e.get("extra") or {}).get("Downloadable")))
    return out


def find(x, probe_left):
    r = dict(x)
    t0 = time.time()
    got, how = None, None
    if x["num"]:
        rows = cdx(f"www.deviantart.com/download/{x['num']}/", prefix=True)
        r["dl_captures"] = None if rows is None else len(rows)
        if rows:
            got, how = try_capture(rows), "download link"
    if not got and x["download"] and "/download/" not in x["download"]:
        got, how = try_capture(cdx(x["download"]) or []), "known file link"
    if not got and x["page"]:
        links = links_in_page(x["page"])
        r["page_links"] = links[:5]
        for link in links[:3]:
            base = link.split("?")[0]
            got = try_capture(cdx(base, prefix=("/download/" in base or "?" in link)) or [])
            if got:
                how = "link in archived page"
                break
    r["wayback"] = dict(got, how=how) if got else None
    if x["uuid"] and os.environ.get("DA_CLIENT_ID"):
        probe = probe_left[0] > 0 and not got
        r["api"] = api_state(x["uuid"], probe)
        if probe and r["api"].get("downloadable"):
            probe_left[0] -= 1
    r["secs"] = round(time.time() - t0, 1)
    return r


def summary(rows):
    c = Counter()
    for r in rows:
        g = r["group"]
        c[(g, "total")] += 1
        if r.get("wayback"):
            c[(g, "file in Wayback")] += 1
            c[(g, "  via " + r["wayback"]["how"])] += 1
            c[(g, "  kind " + r["wayback"]["kind"])] += 1
        elif r.get("dl_captures") is None and r.get("num"):
            c[(g, "lookup failed")] += 1
        a = r.get("api")
        if a:
            c[(g, "api: up" if a.get("alive") else "api: gone")] += 1
            if a.get("downloadable"):
                c[(g, "api: downloadable")] += 1
                if not r.get("wayback"):
                    c[(g, "api: downloadable, not in Wayback")] += 1
            if a.get("download"):
                c[(g, "api download " + ("ok" if a["download"]["ok"] else "refused"))] += 1
    return {f"{g}: {k}": v for (g, k), v in sorted(c.items())}


def sample(n):
    rnd = random.Random(20261215)
    es = entries()
    groups = {
        "cc, no uuid (likely gone)": [e for e in es if e["src"] == "deviantart_cc" and not e["uuid"]],
        "cc, marked downloadable": [e for e in es if e["src"] == "deviantart_cc" and e["downloadable"] == "yes"],
        "cc, other": [e for e in es if e["src"] == "deviantart_cc" and e["uuid"] and not e["downloadable"]],
        "api (live, downloadable when found)": [e for e in es if e["src"] == "deviantart_api"],
        "known download links": [e for e in es if e["download"]],
    }
    out = []
    for g, pool in groups.items():
        print(f"{g}: {len(pool)} entries", flush=True)
        for e in rnd.sample(pool, min(n, len(pool))):
            out.append(dict(e, group=g))
    return out


def list_downloads(budget):
    """{numeric id: [cdx rows]}: every captured www.deviantart.com/download/... url, listed page by page (one request
    per 50,000 urls instead of one per deviation). Stops early after BUDGET seconds; returns (rows, finished)."""
    out, key, t0, pages = {}, None, time.time(), 0
    while time.time() - t0 < budget:
        q = (f"{WB}/cdx/search/cdx?url=www.deviantart.com/download/&matchType=prefix&output=json"
             f"&fl=timestamp,original,statuscode,mimetype,length&filter=statuscode:[23]..&collapse=urlkey&limit=50000&showResumeKey=true")
        if key:
            q += "&resumeKey=" + urllib.parse.quote(key)
        rows = None
        for attempt in range(5):
            t1 = time.time()
            STATS["cdx requests"] += 1
            try:
                with archive.cdx_call(q, 300) as r:
                    rows = json.load(r)
                STATS["cdx secs"] += time.time() - t1
                break
            except Exception as e:
                STATS["cdx secs"] += time.time() - t1
                STATS["cdx " + (f"http {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__)] += 1
                time.sleep(15 * 2 ** attempt)
        if rows is None:
            print("listing failed at page", pages, flush=True)
            return out, False
        key = None
        if len(rows) > 1 and rows[-2] == []:
            key, rows = rows[-1][0], rows[:-2]
        for row in rows[1:]:
            m = re.search(r"/download/(\d+)", row[1])
            if m:
                out.setdefault(m.group(1), []).append(tuple(row))
        pages += 1
        print(f"listing page {pages}: {len(out)} deviations with a captured download link ({round(time.time() - t0)}s)", flush=True)
        if not key:
            return out, True
    return out, False


def index(outp, budget):
    """Whole museum: list captured download links once, then check each museum deviation that has one."""
    es = entries()
    listed, done = list_downloads(budget)
    print(f"listing {'finished' if done else 'STOPPED EARLY'}: {len(listed)} deviations on deviantART have a captured download link", flush=True)
    hits = [e for e in es if e["num"] in listed]
    print(f"museum: {len(es)} deviantART entries, {len(hits)} with a captured download link", flush=True)
    by = Counter(e["src"] + (", no uuid" if not e["uuid"] else "") for e in es)
    hit_by = Counter(e["src"] + (", no uuid" if not e["uuid"] else "") for e in hits)
    found, t0, check_budget = [], time.time(), int(os.environ.get("CHECK_BUDGET", "5400"))
    rnd = random.Random(1)
    hits = rnd.sample(hits, len(hits))  # a time-limited check is then an even sample of all hits
    for i, e in enumerate(hits):
        if time.time() - t0 > check_budget:
            print(f"check budget reached after {i} of {len(hits)} hits", flush=True)
            break
        got = try_capture(listed[e["num"]])
        found.append(dict(e, wayback=got))
        print(f"[{i + 1}/{len(hits)}] {e['src'][:16]:16} {(e['title'] or '')[:40]:40} "
              f"{'FILE ' + got['kind'] + ' ' + str(got['size']) if got else 'capture is not the file'}", flush=True)
        if i % 25 == 24:
            json.dump(found, open(outp, "w"), indent=1)
    ok = Counter(e["src"] + (", no uuid" if not e["uuid"] else "") for e in found if e["wayback"])
    chk = Counter(e["src"] + (", no uuid" if not e["uuid"] else "") for e in found)
    json.dump(found, open(outp, "w"), indent=1)
    for k in sorted(by):
        print(f"SUMMARY {k}: {by[k]} entries, {hit_by[k]} with a captured download link, {chk[k]} of those checked, {ok[k]} hold the file itself")
    print("REQUESTS", {k: round(v) for k, v in STATS.items()})
    for e in found:
        if e["wayback"]:
            print("FOUND", json.dumps({k: e.get(k) for k in ("id", "title", "page", "wayback")}))


def main():
    mode, outp = sys.argv[1], sys.argv[2]
    if mode == "index":
        return index(outp, int(sys.argv[3]) if len(sys.argv) > 3 else 7200)
    if mode == "sample":
        todo = sample(int(sys.argv[3]) if len(sys.argv) > 3 else 30)
        shards, shard = int(os.environ.get("SHARDS", "1")), int(os.environ.get("SHARD", "0"))
        todo = todo[shard::shards]
        probe_left = [int(sys.argv[4]) if len(sys.argv) > 4 else 5]
    else:
        es = entries()
        start = int(sys.argv[3]) if len(sys.argv) > 3 else 0
        count = int(sys.argv[4]) if len(sys.argv) > 4 else len(es)
        todo = [dict(e, group=e["src"]) for e in es[start:start + count]]
        probe_left = [0]
    rows = []
    for i, x in enumerate(todo):
        r = find(x, probe_left)
        rows.append(r)
        w = r.get("wayback")
        print(f"[{i + 1}/{len(todo)}] {r['group'][:22]:22} {(r['title'] or '')[:40]:40} "
              f"{'FILE ' + w['kind'] + ' ' + str(w['size']) + ' via ' + w['how'] if w else 'no file'}"
              f"{' | api ' + json.dumps(r['api'])[:160] if r.get('api') else ''} ({r['secs']}s)", flush=True)
        print("   stats so far:", {k: round(v) for k, v in STATS.items()}, flush=True) if i % 10 == 9 else None
        if i % 10 == 9:
            json.dump({"rows": rows, "summary": summary(rows)}, open(outp, "w"), indent=1)
    s = summary(rows)
    json.dump({"rows": rows, "summary": s}, open(outp, "w"), indent=1)
    print(json.dumps(s, indent=1))
    print("REQUESTS", {k: round(v) for k, v in STATS.items()})
    for r in rows:  # the report artifact is not always reachable, so the log carries every row
        print("ROW", json.dumps({k: r.get(k) for k in ("group", "title", "page", "download", "dl_captures", "page_links", "wayback", "api", "secs")}))


if __name__ == "__main__":
    main()
