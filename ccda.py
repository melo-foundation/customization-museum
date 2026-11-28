"""deviantART pages in Common Crawl's URL index (2013-2019, when deviantART still had categories).

  python3 ccda.py CRAWL [MAX_FILES]
    -> ccda-<CRAWL>.tsv.gz: kind, url, status, warc_filename, offset, length, slugmatch
       kind = browse (old category listing pages under /customization/) or art (every item page;
       slugmatch=1 when the title slug suggests a skin/theme); a summary line goes to stdout.
"""
import gzip, io, re, sys, time, urllib.request
import duckdb

BASE = "https://data.commoncrawl.org/"
# index files are sorted by SURT key: the range filter lets DuckDB skip row groups outside deviantart.com
# words that show up in skin/theme item slugs; the category is read later from the stored page itself
SLUG = r"(skin|theme|visual.?style|msstyle|uxtheme|winamp|wmp|media.?player|messenger|msn|wlm|plus|trillian|miranda|sonique|cursor|iconpackager|objectdock|rocketdock|windowblinds|stardock|xp|vista|luna|aero)"

crawl = sys.argv[1]
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
with urllib.request.urlopen(f"{BASE}crawl-data/{crawl}/cc-index-table.paths.gz", timeout=120) as r:
    files = [BASE + p for p in gzip.decompress(r.read()).decode().split() if "/subset=warc/" in p]
files = files[:limit] if limit else files
print(crawl, len(files), "index files", flush=True)

con = duckdb.connect()
con.sql("INSTALL httpfs; LOAD httpfs; SET http_retries=8; SET http_retry_wait_ms=2000;")
out = gzip.open(f"ccda-{crawl}.tsv.gz", "wt")
art_total = browse = art_kept = 0
for i, f in enumerate(files):
    for attempt in range(6):
        try:
            rows = con.execute(
                """SELECT url_host_name, url_path, url, fetch_status, warc_filename, warc_record_offset, warc_record_length
                   FROM read_parquet(?) WHERE url_surtkey >= 'com,deviantart' AND url_surtkey < 'com,deviantart~'
                     AND url_host_registered_domain = 'deviantart.com'
                     AND (url_path LIKE '/art/%' OR url_path LIKE '%/customization%')""", [f]).fetchall()
            break
        except Exception as e:
            print("retry", attempt, str(e)[:120].replace("\n", " "), flush=True)
            time.sleep(10 * (attempt + 1))
    else:
        print("giving up on", f, flush=True)
        continue
    for host, path, url, status, wf, off, ln in rows:
        p = path.lower()
        if "/customization" in p and not p.startswith("/art/"):
            kind = "browse"; browse += 1
        else:
            art_total += 1
            kind = "art"
            art_kept += bool(re.search(SLUG, p))
        sm = int(bool(re.search(SLUG, p))) if kind == "art" else 0
        out.write("\t".join(str(x) for x in (kind, url, status, wf, off, ln, sm)) + "\n")
    print(f"{i + 1}/{len(files)} files: {art_total} item pages, {art_kept} with skin-like slugs, {browse} category pages", flush=True)
print(f"SUMMARY {crawl}: {art_total} item pages, {art_kept} with skin-like slugs, {browse} category pages", flush=True)
