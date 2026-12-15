"""Do the museum's saved downloads hold the real file? Read-only audit, run on GitHub Actions (archive.org is
not reachable from everywhere).

  python3 devtools/filecheck.py [CDX_PER_SOURCE] [FETCH_PER_SOURCE] [OUTDIR]

For each source, a seeded random sample of download urls the state file counts as saved:
  1. CDX: status code, mime type and size of the very capture the site links to.
  2. Fetch: the link the site shows (web/<ts>id_/<url>), redirects followed as a visitor's browser would, and look
     at what comes back: file signature, size, html title (login pages, error pages, file-host landing pages).
Also counts, per source, download urls that are never queued at all (no download field, or a link kept in "extra").
Writes OUTDIR/summary.md and OUTDIR/samples.tsv. Changes nothing else.
"""
import collections, glob, io, json, os, random, re, sys, time, urllib.error, urllib.parse, urllib.request, zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from archive import STATE, host_of, norm  # noqa: E402
from lib import UA, load  # noqa: E402

CDX_GAP, FETCH_GAP = 3.0, 2.0  # gentle: archive-check may run at the same time
_last = {"cdx": 0.0, "fetch": 0.0}


def pace(kind, gap):
    w = _last[kind] + gap - time.time()
    if w > 0:
        time.sleep(w)
    _last[kind] = time.time()


def cdx_capture(url, ts):
    """(status, mime, length) of the capture at ts, or None."""
    q = ("https://web.archive.org/cdx/search/cdx?url=" + urllib.parse.quote(url, safe="") +
         f"&from={ts}&to={ts}&output=json&fl=timestamp,statuscode,mimetype,length&limit=5")
    for attempt in range(4):
        pace("cdx", CDX_GAP)
        try:
            with urllib.request.urlopen(urllib.request.Request(q, headers={"User-Agent": UA}), timeout=60) as r:
                body = r.read()
            rows = json.loads(body) if body.strip() else []
            for row in rows[1:]:
                if row[0] == ts:
                    return row[1], row[2], row[3]
            return None
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(90)
            else:
                time.sleep(5 * 2 ** attempt)
        except Exception:
            time.sleep(5 * 2 ** attempt)
    return ("lookup-failed", "", "")


SIGS = [(b"PK\x03\x04", "zip"), (b"PK\x05\x06", "zip"), (b"Rar!", "rar"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"\x1f\x8b", "gzip"),
        (b"BZh", "bzip2"), (b"MZ", "exe/dll"), (b"MSCF", "cab"), (b"\x89PNG", "png"), (b"GIF8", "gif"), (b"\xff\xd8\xff", "jpeg"),
        (b"BM", "bmp"), (b"\x00\x00\x01\x00", "ico"), (b"\x00\x00\x02\x00", "cur"), (b"RIFF", "riff (ani/wav)"), (b"%PDF", "pdf"),
        (b"\xd0\xcf\x11\xe0", "ole (msi/doc)"), (b"ITSF", "chm"), (b"\x60\xea", "arj"), (b"SZDD", "ms-compress")]
LOGIN = re.compile(r"log ?in|sign ?in|signin|login|register|members? only|account", re.I)
LANDING = re.compile(r"mediafire|depositfiles|google drive|dropbox|rapidshare|megaupload|easy-share|sendspace|4shared|deviantart", re.I)


def classify(data, ctype):
    for sig, name in SIGS:
        if data.startswith(sig):
            return name
    head = data[:4096].lstrip().lower()
    if head.startswith((b"<!doctype", b"<html", b"<head", b"<?xml", b"<script", b"<body")) or b"<html" in head or "html" in ctype:
        return "html"
    if b"\x00" not in data[:512] and all(32 <= c < 127 or c in (9, 10, 13) for c in data[:256]):
        return "text"
    return "binary (other)"


def fetch(url, ts):
    """What a visitor gets from the site's link. Returns dict."""
    link = f"https://web.archive.org/web/{ts}id_/{url}"
    out = {"link": link}
    for attempt in range(2):
        pace("fetch", FETCH_GAP)
        try:
            req = urllib.request.Request(link, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=45) as r:
                out["http"] = r.status
                out["final"] = r.geturl()
                ctype = r.headers.get("Content-Type", "")
                clen = r.headers.get("Content-Length")
                data = r.read(15 * 1024 * 1024 + 1)
                out["size"] = int(clen) if clen and clen.isdigit() else len(data)
                out["truncated"] = len(data) > 15 * 1024 * 1024
            break
        except urllib.error.HTTPError as e:
            out["http"], out["final"] = e.code, link
            try:
                data, ctype = e.read(200000), e.headers.get("Content-Type", "")
            except Exception:
                data, ctype = b"", ""
            out["size"] = len(data)
            if e.code not in (429, 502, 503, 504):
                break
            time.sleep(60 if e.code == 429 else 10)
        except Exception as e:
            out.update(http=type(e).__name__, final=link, size=0)
            data, ctype = b"", ""
            time.sleep(5)
    out["type"] = classify(data, ctype) if data else "empty"
    if out["type"] == "html":
        m = re.search(rb"<title[^>]*>(.*?)</title>", data[:200000], re.I | re.S)
        out["title"] = re.sub(r"\s+", " ", (m.group(1) if m else b"").decode("utf-8", "replace")).strip()[:90]
    if out["type"] == "zip" and not out.get("truncated"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                bad = z.testzip()
                out["zipok"] = "ok, %d files" % len(z.namelist()) if bad is None else "bad member " + bad
        except Exception as e:
            out["zipok"] = "broken: " + type(e).__name__
    return out


def verdict(cdx, f):
    """file / login / landing page / error / other html / missing."""
    t = f.get("type")
    final = f.get("final", "")
    title = f.get("title", "")
    if f.get("http") != 200:
        return "error"
    if t == "html":
        if LOGIN.search(title) or re.search(r"login|signin|sign_in|/join|register", final, re.I):
            return "login page"
        if LANDING.search(title) or LANDING.search(final.split("id_/", 1)[-1]):
            return "file-host page"
        if re.search(r"not found|404|error|page cannot|unavailable|no longer", title, re.I):
            return "error page"
        return "other html"
    if t in ("empty", "text"):
        return t
    if f.get("zipok", "ok").startswith(("broken", "bad")):
        return "broken file"
    return "file"


def main(n_cdx=40, n_fetch=12, outdir="reports/filecheck"):
    state = load(STATE)
    rng = random.Random(20261215)
    os.makedirs(outdir, exist_ok=True)
    rows, summary = [], []
    # ours: the state's ts came from our own Save Page Now job, not from a CDX lookup
    only = [x for x in os.environ.get("SOURCES", "").split(",") if x]
    files = [f for f in sorted(glob.glob("data/*.json")) if not f.endswith(STATE)]
    if only:
        files = [f"data/{x}.json" for x in only if os.path.exists(f"data/{x}.json")]
    for f in files:
        src = os.path.basename(f)[:-5]
        entries = json.load(open(f, encoding="utf-8"))
        c = collections.Counter(entries=len(entries))
        saved = []
        for e in entries:
            d = e.get("download")
            for k, v in (e.get("extra") or {}).items():
                if isinstance(v, str) and v.startswith("http") and "archive.org" not in host_of(v):
                    c["extra_links"] += 1
            if not d:
                c["no_download"] += 1
                continue
            if host_of(d).endswith("archive.org"):
                c["on_archive_org"] += 1
                continue
            s = state.get(d) or {}
            if s.get("ts") and s["ts"] != "2":
                saved.append((d, s["ts"], s.get("u") or d))
            elif s.get("ts") == "2":
                c["recovered"] += 1
            elif s.get("fails", 0) >= 3:
                c["given_up"] += 1
            else:
                c["missing"] += 1
        c["saved"] = len(saved)
        rng.shuffle(saved)
        verdicts = collections.Counter()
        cdxv = collections.Counter()
        # the biggest sources get a bigger sample
        big = 2.5 if len(saved) > 5000 else 1
        nc, nf = int(n_cdx * big), int(n_fetch * big)
        for i, (d, ts, orig) in enumerate(saved[:nc]):
            cap = cdx_capture(orig, ts)
            st, mime, ln = cap if cap else ("not-in-cdx", "", "")
            cdxv["redirect" if st.startswith("3") else ("html" if st == "200" and "html" in mime else ("file" if st == "200" else st))] += 1
            row = {"source": src, "url": d, "ts": ts, "cdx_status": st, "cdx_mime": mime, "cdx_len": ln,
                   "ours": 1 if (state.get(d) or {}).get("saved") else ""}
            if i < nf:
                fr = fetch(orig, ts)
                row.update(fr)
                v = verdict(cap, fr)
                row["verdict"] = v
                verdicts[v] += 1
            rows.append(row)
            print(src, st, mime, row.get("verdict", ""), row.get("type", ""), row.get("title", ""), d, flush=True)
        summary.append((src, c, cdxv, verdicts))
        write(outdir, rows, summary)
        if os.environ.get("FILECHECK_PUSH"):
            # partial results reach the branch after every source
            os.system(f"git add {outdir} && git commit -qm 'filecheck: {src}' && git push -q origin HEAD:{os.environ['FILECHECK_PUSH']}")


def write(outdir, rows, summary):
    cols = ["source", "ours", "verdict", "type", "size", "zipok", "title", "http", "cdx_status", "cdx_mime", "cdx_len", "ts", "url", "final"]
    with open(os.path.join(outdir, "samples.tsv"), "w", encoding="utf-8") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in rows:
            fh.write("\t".join(str(r.get(k, "")).replace("\t", " ").replace("\n", " ") for k in cols) + "\n")
    with open(os.path.join(outdir, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# Saved downloads: real files or not ({time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())})\n\n")
        fh.write("saved = state file has a capture; cdx = sample of those captures by CDX status; fetch = sample fetched as the site links it.\n\n")
        fh.write("| source | entries | no download | link only in extra | on archive.org | saved | missing | given up | cdx sample | fetch verdicts |\n|---|---|---|---|---|---|---|---|---|---|\n")
        for src, c, cdxv, v in summary:
            fmt = lambda x: ", ".join(f"{k} {n}" for k, n in x.most_common()) or "-"
            fh.write(f"| {src} | {c['entries']} | {c['no_download']} | {c['extra_links']} | {c['on_archive_org']} | {c['saved']} | {c['missing']} | {c['given_up']} | {fmt(cdxv)} | {fmt(v)} |\n")


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[0]) if a else 40, int(a[1]) if len(a) > 1 else 12, a[2] if len(a) > 2 else "reports/filecheck")
