"""Pages whose URL path mentions visual-style keywords, in one Common Crawl crawl (finds sites that host uxtheme themes).

  python3 cckw.py CRAWL [MAX_FILES]   -> cckw-<CRAWL>.tsv (host, url, status)
"""
import gzip, sys, urllib.request
import duckdb

BASE = "https://data.commoncrawl.org/"
PATTERN = r"(uxtheme|uxstyle|msstyle|visual.?style|themepatcher|theme.?patcher)"

crawl = sys.argv[1]
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
with urllib.request.urlopen(f"{BASE}crawl-data/{crawl}/cc-index-table.paths.gz", timeout=120) as r:
    files = [BASE + p for p in gzip.decompress(r.read()).decode().split() if "/subset=warc/" in p]
files = files[:limit] if limit else files
con = duckdb.connect()
con.sql("INSTALL httpfs; LOAD httpfs; SET http_retries=8; SET http_retry_wait_ms=2000;")
out = open(f"cckw-{crawl}.tsv", "w")
hits = 0
for i, f in enumerate(files):
    rows = con.execute("SELECT url_host_name, url, fetch_status FROM read_parquet(?) WHERE regexp_matches(lower(url_path), ?)", [f, PATTERN]).fetchall()
    for r in rows:
        out.write("\t".join(str(x) for x in r) + "\n")
    hits += len(rows)
    out.flush()
    print(f"{i + 1}/{len(files)} files, {hits} hits", flush=True)
