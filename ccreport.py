"""Merge ccscan results and rank the hosts the museum doesn't take files from yet.

  python3 ccreport.py SCAN_DIR OUT_DIR
SCAN_DIR holds ccscan-<CRAWL>.tsv / .done files (any depth). Writes to OUT_DIR:
  summary.md    coverage per crawl, unique urls per extension, top new hosts
  hosts.tsv     host, urls, urls_200, known (1 = already in data/ or candidates/), top extensions
  urls.tsv.gz   ext, host, url, best status, mime, crawls seen in
and prints summary.md.
"""
import collections, glob, gzip, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ccscan import FIRST_EXTS, classify  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))


def bare(h):
    h = (h or "").lower().split(":")[0]
    return h[4:] if h.startswith("www.") else h


def known_hosts():
    hosts = set()
    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and o.startswith("http"):
            m = re.match(r"https?://([^/?#]+)", o)
            if m:
                hosts.add(bare(m.group(1)))
    for f in glob.glob(os.path.join(ROOT, "data", "*.json")) + glob.glob(os.path.join(ROOT, "candidates", "*.json")):
        if os.path.basename(f) in ("archive_state.json",):
            continue
        try:
            walk(json.load(open(f)))
        except Exception:
            pass
    return hosts


def main(scan_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    urls = {}
    coverage = {}
    for f in sorted(glob.glob(os.path.join(scan_dir, "**", "ccscan-*.tsv"), recursive=True)):
        crawl = re.search(r"CC-MAIN-\d+-\d+", f)
        crawl = crawl.group(0) if crawl else os.path.basename(f)
        done = f[:-4] + ".done"
        coverage[crawl] = len(set(open(done).read().split())) if os.path.exists(done) else None
        for line in open(f, encoding="utf-8", errors="replace"):
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 5:
                continue
            ext, host, url, status, mime = parts
            ext = classify(urlsplit(url).path, host)  # same rules for results from older runs
            if not ext:
                continue
            u = urls.get(url)
            if u is None:
                urls[url] = [ext, bare(host), status, mime, {crawl}]
            else:
                u[4].add(crawl)
                if status == "200" and u[2] != "200":
                    u[2], u[3] = status, mime
    known = known_hosts()
    per_ext = collections.Counter(u[0] for u in urls.values())
    per_ext_hosts = collections.defaultdict(set)
    hosts = collections.defaultdict(lambda: [0, 0, collections.Counter()])
    for url, (ext, host, status, mime, crawls) in urls.items():
        per_ext_hosts[ext].add(host)
        h = hosts[host]
        h[0] += 1
        h[1] += status == "200"
        h[2][ext] += 1
    ranked = sorted(hosts.items(), key=lambda kv: -kv[1][0])

    with open(os.path.join(out_dir, "hosts.tsv"), "w") as o:
        o.write("host\turls\turls_200\tknown\texts\n")
        for host, (n, ok, exts) in ranked:
            o.write(f"{host}\t{n}\t{ok}\t{int(host in known)}\t{' '.join(f'{e}:{c}' for e, c in exts.most_common(5))}\n")
    with gzip.open(os.path.join(out_dir, "urls.tsv.gz"), "wt") as o:
        for url, (ext, host, status, mime, crawls) in sorted(urls.items(), key=lambda kv: (kv[1][1], kv[0])):
            o.write(f"{ext}\t{host}\t{url}\t{status}\t{mime}\t{len(crawls)}\n")

    first = set(FIRST_EXTS)
    old_n = sum(c for e, c in per_ext.items() if e in first)
    lines = ["# Common Crawl scan", ""]
    cov = [v for v in coverage.values() if v is not None]
    lines.append(f"{len(coverage)} crawls, {sum(cov)} index files scanned, {len(urls)} unique urls "
                 f"on {len(hosts)} hosts ({sum(1 for h in hosts if h not in known)} hosts not in data/ or candidates/).")
    lines.append(f"Urls with the original {len(FIRST_EXTS)} extensions: {old_n}. With the added ones: {len(urls) - old_n}.")
    lines += ["", "## Per extension", "", "ext | urls | hosts | added", "--- | --- | --- | ---"]
    for e, c in per_ext.most_common():
        lines.append(f"{e} | {c} | {len(per_ext_hosts[e])} | {'' if e in first else 'yes'}")
    lines += ["", "## Top hosts not in the museum yet", "", "host | urls | status 200 | extensions", "--- | --- | --- | ---"]
    for host, (n, ok, exts) in [kv for kv in ranked if kv[0] not in known][:80]:
        lines.append(f"{host} | {n} | {ok} | {' '.join(f'{e}:{c}' for e, c in exts.most_common(4))}")
    lines += ["", "## Coverage per crawl (index files done)", ""]
    lines.append(", ".join(f"{c} {v if v is not None else '?'}" for c, v in sorted(coverage.items())))
    text = "\n".join(lines) + "\n"
    open(os.path.join(out_dir, "summary.md"), "w").write(text)
    print(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
