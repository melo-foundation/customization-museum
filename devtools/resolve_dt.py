"""Find the real download link (desktopthemes.co/download/<n>/) for DesktopThemes entries, from saved copies of each
item page (and of the attachment page, where the entry links one). Read-only toward archive.org. Writes
reports/dt/<shard>.json {entry id: download url} and pushes it to the branch it ran on every 50 entries."""
import json, os, re, sys, time, urllib.request
SHARDS, SHARD = int(sys.argv[1]), int(sys.argv[2])
UA = "Mozilla/5.0 (X11; Linux x86_64) customization-museum resolver"
WB = "https://web.archive.org"
LINK = re.compile(r"https?://(?:www\.)?desktopthemes\.co/download/\d+/?")
st = json.load(open("data/archive_state.json"))
entries = [e for i, e in enumerate(json.load(open("data/desktopthemesco.json"))) if i % SHARDS == SHARD]
out_path = f"reports/dt/{SHARD}.json"
os.makedirs("reports/dt", exist_ok=True)
found = json.load(open(out_path)) if os.path.exists(out_path) else {}
last = [0.0]


def fetch(ts, url):
    for attempt in range(3):
        wait = last[0] + 8 - time.time()
        if wait > 0:
            time.sleep(wait)
        last[0] = time.time()
        try:
            req = urllib.request.Request(f"{WB}/web/{ts}id_/{url}", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read(400000).decode("latin-1")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return ""
            time.sleep(60 if e.code in (429, 503) else 10)
        except Exception as e:
            print("  retry:", type(e).__name__, str(e)[:60], flush=True)
            time.sleep(120 if "refused" in str(e) else 20)
    return None


def push(msg):
    json.dump(found, open(out_path, "w"), indent=1, sort_keys=True)
    os.system(f"git add reports/dt && git commit -qm '{msg}' && git pull -q --rebase origin {os.environ['PUSH']} && git push -q origin HEAD:{os.environ['PUSH']}")


def publish():
    """Add the links found so far to resolved.json on main, where archive.py and build.py read them."""
    links = {k: (v[0] if isinstance(v, list) else v) for k, v in found.items() if v}
    if not links:
        return
    for attempt in range(5):
        os.system("rm -rf /tmp/main && git clone -q --depth 1 --branch main https://x-access-token:$GH_TOKEN@github.com/$GITHUB_REPOSITORY /tmp/main")
        p = "/tmp/main/resolved.json"
        cur = json.load(open(p)) if os.path.exists(p) else {}
        new = {**cur, **links}
        if new == cur:
            return
        json.dump(new, open(p, "w"), indent=1, sort_keys=True)
        cmd = ("cd /tmp/main && git config user.name 'github-actions[bot]' && "
               "git config user.email '41898282+github-actions[bot]@users.noreply.github.com' && "
               f"git add resolved.json && git commit -qm 'Download links found in saved DesktopThemes pages ({len(new)})' && git push -q origin HEAD:main")
        if os.system(cmd) == 0:
            print("published", len(new), "links to main", flush=True)
            return
        time.sleep(20 * (attempt + 1))


n = 0
for e in entries:
    if e["id"] in found:
        continue
    links, tried = [], []
    for url, archived in ((e.get("download"), (e.get("extra") or {}).get("Archive")), (e.get("page"), None)):
        if not url:
            continue
        s = st.get(url) or {}
        ts = s.get("ts") or (re.search(r"/web/(\d{14})", archived or "") or [None, None])[1]
        if not ts or ts == "2":
            continue
        html = fetch(ts, s.get("u") or url)
        tried.append(html is not None)
        links = sorted(set(LINK.findall(html or "")))
        if links:
            break
    if links:
        found[e["id"]] = links[0] if len(links) == 1 else links
    elif tried and all(tried):
        found[e["id"]] = None  # looked, no link
    n += 1
    print(e["id"], found.get(e["id"], "unsure"), flush=True)
    if n % 50 == 0:
        push(f"dt resolve {SHARD}: {n}")
    if n % 150 == 0:
        publish()
push(f"dt resolve {SHARD}: done")
publish()
