"""Try the file check (archive.vet) on a real sample of saved urls, without changing the real state.
Writes reports/vetsample/summary.md and samples.tsv and pushes them to VET_PUSH after every 10 urls.
Then merges the results into the state as archive-check would, rebuilds, and checks what the site would link."""
import collections, copy, glob, json, os, random, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import archive
from lib import load

OUT = "reports/vetsample"
os.makedirs(OUT, exist_ok=True)
state = load(archive.STATE)
kinds = {}
urls = archive.all_urls(kinds)
src_of = {}
for f in glob.glob("data/*.json"):
    if f.endswith(archive.STATE):
        continue
    src = os.path.basename(f)[:-5]
    for e in json.load(open(f, encoding="utf-8")):
        for k in ("download", "page"):
            if e.get(k):
                src_of.setdefault(e[k], src)
        m = (e.get("extra") or {}).get("Mirror")
        if isinstance(m, str):
            src_of.setdefault(m, src)

due = [u for u in urls if archive.vet_due(u, kinds, state)]
rnd = random.Random(20261215)
rnd.shuffle(due)
by = collections.defaultdict(list)
for u in due:
    kind = kinds[u][0]
    if kind != "download":
        by["our pages"].append(u)
    elif archive.host_of(u) in archive.LOGIN_WALLED:
        by["wincustomize downloads"].append(u)
    elif state[u].get("saved"):
        by["our downloads"].append(u)
    else:
        by["other downloads"].append(u)
# spread the "other" pick over sources
others, seen = [], collections.Counter()
for u in by["other downloads"]:
    if seen[src_of.get(u)] < 2:
        others.append(u)
        seen[src_of.get(u)] += 1
plan = [("wincustomize downloads", by["wincustomize downloads"][:12]), ("our downloads", by["our downloads"][:16]),
        ("other downloads", others[:36]), ("our pages", by["our pages"][:10])]
counts = {k: len(v) for k, v in by.items()}
print("due:", counts, flush=True)

work = copy.deepcopy(state)
rows, done = [], 0


def write():
    tally = collections.defaultdict(collections.Counter)
    for r in rows:
        tally[r[0]][r[4]] += 1
    secs = [r[5] for r in rows]
    with open(f"{OUT}/summary.md", "w") as f:
        f.write("# File check on a real sample\n\n")
        f.write(f"Captures due for the check in the full state: {counts}\n\n")
        f.write(f"Checked {len(rows)}; median {sorted(secs)[len(secs)//2] if secs else 0:.0f} s each, total {sum(secs)/60:.0f} min\n\n")
        for g, c in tally.items():
            f.write(f"- {g}: {dict(c)}\n")
    with open(f"{OUT}/samples.tsv", "w") as f:
        f.write("group\tsource\turl\tbefore\tresult\tseconds\tafter\n")
        for r in rows:
            f.write("\t".join(map(str, r)) + "\n")


def push(msg):
    if os.environ.get("VET_PUSH"):
        os.system(f"git add {OUT} && git commit -qm '{msg}' && git push -q origin HEAD:{os.environ['VET_PUSH']}")


deadline = time.time() + float(os.environ.get("VET_BUDGET", "9000"))
for group, us in plan:
    def log(u, got, secs, group=group):
        rows.append((group, src_of.get(u), u, befores[u], got, secs, json.dumps(work[u], sort_keys=True)))
        print(group, got, u, flush=True)
        if len(rows) % 10 == 0:
            write()
            push(f"vetsample: {len(rows)}")
    befores = {u: json.dumps(work[u], sort_keys=True) for u in us}
    # the same loop archive-check runs (archive.save there writes the run's copy of the state, as in CI)
    archive.vet_many(us, work, kinds, deadline, log)
write()

# what archive-check does next: merge the run's state into main's, rebuild, and see what the site links
changed = {r[2] for r in rows if r[3] != r[6]}
json.dump(work, open("/tmp/run_state.json", "w"))
archive.save(archive.STATE, state)  # main's state as it was: vet_many saved the run's copy over it
subprocess.run([sys.executable, "archive.py", "merge", "/tmp/run_state.json"], check=True)
merged = load(archive.STATE)
bad = [u for u in changed if json.dumps(merged.get(u), sort_keys=True) != json.dumps(work[u], sort_keys=True)]
subprocess.run([sys.executable, "build.py"], check=True, stdout=subprocess.DEVNULL)
subprocess.run([sys.executable, "archive.py", "stats"], check=True)
with open(f"{OUT}/summary.md", "a") as f:
    f.write(f"\nMerge into main's state: {len(changed)} changed urls, {len(bad)} not carried over {bad[:5]}\n")
    f.write("Build after merge: ok\n")
subprocess.run(["git", "checkout", "-q", "--", "data", "idx", "themes", "site", "app", "type", "item"], check=False)
push("vetsample: done")
