"""Plan fetch phases.
  python3 ccplan.py 1 POINTERS.tsv.gz LIST1.tsv.gz             slug-matched ids
  python3 ccplan.py 2 POINTERS.tsv.gz LIST2.tsv.gz RESULTS_DIR  other ids by authors with a customization/skins item
"""
import glob, gzip, json, re, sys

def author(url):
    m = re.match(r"https?://([^./]+)\.deviantart\.com/art/", url) or re.match(r"https?://(?:www\.)?deviantart\.com/([^/]+)/art/", url)
    return m.group(1).lower() if m else None

phase, ptr, out = sys.argv[1], sys.argv[2], sys.argv[3]
rows = [l.rstrip("\n").split("\t") for l in gzip.open(ptr, "rt")]
if phase == "1":
    sel = [r for r in rows if r[6] == "1"]
else:
    done, skin_authors = set(), set()
    for f in glob.glob(sys.argv[4] + "/**/*.jsonl.gz", recursive=True):
        for l in gzip.open(f, "rt"):
            try:
                o = json.loads(l)
            except Exception:
                continue
            done.add(o["id"])
            if (o.get("cat") or "").startswith("customization/skins"):
                a = author(o["url"])
                if a:
                    skin_authors.add(a)
    print("skin authors", len(skin_authors), "phase1 done", len(done))
    sel = [r for r in rows if int(r[0]) not in done and author(r[7]) in skin_authors]
print("selected", len(sel))
with gzip.open(out, "wt") as o:
    for r in sel:
        o.write("\t".join(r) + "\n")
