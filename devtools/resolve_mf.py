"""Find saved copies of the real MediaFire file for each MediaFire download link in the museum. Older saved copies of a
MediaFire file page hold its direct download link (download<n>.mediafire.com/...), and archive.org often saved that
link too. Read-only toward archive.org and MediaFire: solves no checks, signs in nowhere. Writes reports/mf.json
{entry id: direct link or null} to the branch it ran on, and adds the links found to resolved.json on main."""
import glob, json, os, re, time, urllib.parse, urllib.request
UA = "Mozilla/5.0 (X11; Linux x86_64) customization-museum resolver"
WB = "https://web.archive.org"
DL = re.compile(r"https?://download\d*\.mediafire\.com/[^\"'<>\s]+")
KEY = re.compile(r"mediafire\.com/(?:\?|download/|file/|view/|download\.php\?)([a-z0-9]{8,20})", re.I)
out_path = "reports/mf.json"
os.makedirs("reports", exist_ok=True)
found = json.load(open(out_path)) if os.path.exists(out_path) else {}
last = [0.0]


def get(url, n=400000):
    for attempt in range(4):
        wait = last[0] + 8 - time.time()
        if wait > 0:
            time.sleep(wait)
        last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read(n)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return e.read(n) if e.fp else b""
            time.sleep(60 if e.code in (429, 503) else 10)
        except Exception as e:
            print("  retry:", type(e).__name__, str(e)[:60], flush=True)
            time.sleep(90 if "refused" in str(e) else 20)
    return None


def cdx(u, extra=""):
    body = get(f"{WB}/cdx/search/cdx?url={urllib.parse.quote(u, safe='')}&output=json"
               f"&fl=timestamp,original,statuscode,mimetype{extra}", 2000000)
    if body is None:
        return None
    try:
        return json.loads(body)[1:]
    except ValueError:
        return []


def is_file(r):
    return (r[2] == "200" and "html" not in r[3]) or r[3] == "warc/revisit"


def resolve(k):
    """Return (direct link with a saved file, looked everywhere?)."""
    pages, ok = [], True
    for form, extra in ((f"mediafire.com/?{k}", ""), (f"mediafire.com/file/{k}/", "&matchType=prefix"),
                        (f"mediafire.com/download/{k}/", "&matchType=prefix"), (f"mediafire.com/download.php?{k}", "")):
        rows = cdx(form, extra + "&collapse=digest&limit=50")
        if rows is None:
            ok = False
            continue
        pages += [r for r in rows if r[2] in ("200", "301", "302")]
    # newest first, but skip this year's saves: MediaFire now shows saves a bot check instead of the page
    pages = sorted({r[0] + r[1]: r for r in pages if r[0] < "2025"}.values(), key=lambda r: r[0], reverse=True)
    links = []
    for r in pages[:6]:
        html = get(f"{WB}/web/{r[0]}id_/{r[1]}")
        if html is None:
            ok = False
            continue
        for l in DL.findall(html.decode("latin-1")):
            if k.lower() in l.lower() or "/" in l[30:]:
                links.append(l.rstrip("\\"))
        if links:
            break
    for l in dict.fromkeys(links):
        rows = cdx(l)
        if rows is None:
            ok = False
            continue
        for r in rows:
            if is_file(r):
                return r[1], True
    return None, ok


def push(msg):
    json.dump(found, open(out_path, "w"), indent=1, sort_keys=True)
    os.system(f"git add reports/mf.json && git commit -qm '{msg}' && git pull -q --rebase origin {os.environ['PUSH']} && git push -q origin HEAD:{os.environ['PUSH']}")


def publish():
    links = {k: v for k, v in found.items() if v}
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
               f"git add resolved.json && git commit -qm 'File links found in saved MediaFire pages ({len(links)})' && git push -q origin HEAD:main")
        if os.system(cmd) == 0:
            print("published", len(links), "MediaFire links to main", flush=True)
            return
        time.sleep(20 * (attempt + 1))


entries = []
for f in sorted(glob.glob("data/*.json")):
    if "archive_state" in f or "deviantart" in f:
        continue
    d = json.load(open(f))
    for e in d if isinstance(d, list) else []:
        m = KEY.search(e.get("download") or "")
        if m:
            entries.append((e["id"], m.group(1)))
print(len(entries), "MediaFire entries", flush=True)
for n, (eid, k) in enumerate(entries, 1):
    if found.get(eid):
        continue
    link, ok = resolve(k)
    if link or ok:
        found[eid] = link
    print(eid, k, "->", link or ("none" if ok else "unsure"), flush=True)
    if n % 5 == 0:
        push(f"mf resolve: {n}")
push("mf resolve: done")
publish()
print("found", sum(1 for v in found.values() if v), "of", len(entries), flush=True)
