"""Merge ccda-*.tsv.gz parts: one capture per deviation id (prefer status 200, then latest crawl).
  python3 ccmerge.py PARTS_DIR OUT.tsv.gz  -> id, crawl, status, warc_filename, offset, length, slugmatch, url"""
import glob, gzip, os, re, sys
best = {}
per = {}
for f in sorted(glob.glob(os.path.join(sys.argv[1], "ccda-*.tsv.gz"))):
    crawl = re.search(r"CC-MAIN-\d+-\d+", f).group(0)
    ids = set()
    for line in gzip.open(f, "rt"):
        k, url, st, wf, off, ln, sm = line.rstrip("\n").split("\t")
        if k != "art":
            continue
        m = re.search(r"/art/[^/?#]*?-(\d+)(?:[/?#]|$)", url) or re.search(r"/art/(\d+)(?:[/?#]|$)", url)
        if not m:
            continue
        i = int(m.group(1)); ids.add(i)
        key = (st == "200", crawl)
        if i not in best or key >= best[i][0]:
            best[i] = (key, crawl, st, wf, off, ln, sm, url)
    per[crawl] = len(ids)
    print(crawl, len(ids), flush=True)
with gzip.open(sys.argv[2], "wt") as o:
    for i, (_, *r) in sorted(best.items()):
        o.write("\t".join([str(i)] + r) + "\n")
print("unique ids", len(best), "slugmatch", sum(1 for v in best.values() if v[6] == "1"))
