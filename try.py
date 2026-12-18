import sys, collections, json
sys.path.insert(0, "sources"); sys.path.insert(0, ".")
import classicshell as cs
out = cs.scrape()
print("TOTAL", len(out))
c = collections.Counter((e["app"], e["tags"][-1]) for e in out); print(c)
new = [e for e in out if "web.archive.org" in e["extra"]["Copy of page"]]
print("AFTER COPY", len(new), collections.Counter(e["tags"][-1] for e in new), "wayback dl", sum("web.archive.org" in e["download"] for e in new))
for e in out:
    if e["app"] == "Classic Shell" or e in new:
        print("ITEM", e["tags"][-1], e["id"], e["date"], repr(e["title"])[:60], e["extra"].get("File"), e["extra"].get("Size"), "DL", e["download"][:90], "PV", (e["preview"] or "")[:60])
