"""Read-only look at what the Wayback Machine and MediaFire's public API hold for the museum's MediaFire links.
Writes reports/mfprobe.txt and pushes it to this branch. Saves nothing, solves no checks, signs in nowhere."""
import json, os, re, subprocess, time, urllib.parse, urllib.request
UA = "Mozilla/5.0 (X11; Linux x86_64) customization-museum probe"
WB = "https://web.archive.org"
out = []
def log(*a):
    line = " ".join(str(x) for x in a); print(line, flush=True); out.append(line)

def get(url, n=300000, timeout=60, gap=8):
    time.sleep(gap)
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.headers.get("Content-Type", ""), r.headers.get("Content-Disposition", ""), r.geturl(), r.read(n)
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type", ""), "", url, (e.read(n) if e.fp else b"")
        except Exception as e:
            err = type(e).__name__ + " " + str(e)[:80]
            time.sleep(60 * (i + 1))
    return None, err, "", url, b""

def kind(ct, body):
    if body[:2] in (b"PK", b"Ra", b"7z", b"MZ") or body[:4] == b"\x1f\x8b\x08\x00": return "FILE"
    if "html" in ct or body.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
        t = body.decode("latin-1").lower()
        if "just a moment" in t or "cf-challenge" in t or "challenge-platform" in t: return "html-botcheck"
        return "html"
    return "other:" + ct

def key_of(u):
    m = re.search(r"mediafire\.com/(?:\?|download/|file/|view/)([a-z0-9]{8,20})", u, re.I)
    return m and m.group(1)

def cdx(u, extra=""):
    st, ct, _, _, body = get(f"{WB}/cdx/search/cdx?url={urllib.parse.quote(u, safe='')}&output=json&fl=timestamp,original,statuscode,mimetype,length{extra}", gap=4)
    try: return json.loads(body)[1:]
    except Exception: return None

DL = re.compile(r"https?://download\d*\.mediafire\.com/[^\"'<> ]+")
st = json.load(open("data/archive_state.json"))
urls = [u for u in st if "mediafire.com" in u.lower()]
tally = {}
def count(k): tally[k] = tally.get(k, 0) + 1
for u in urls:
    k = key_of(u); s = st[u]; log(f"\n## {u}  key={k} ts={s.get('ts')}")
    found_file = False
    # 1. the capture the museum links now
    if s.get("ts"):
        c = get(f"{WB}/web/{s['ts']}id_/{s.get('u') or u}")
        kd = kind(c[1], c[4]); log("   museum capture:", c[0], kd, c[2][:80], "final=", c[3][:140], "len", len(c[4]))
        count("museum capture " + kd); found_file |= kd == "FILE"
        links = sorted(set(DL.findall(c[4].decode("latin-1")))) if kd.startswith("html") else []
        for l in links[:3]:
            log("   direct link in page:", l[:200])
            rows = cdx(l)
            log("     wayback captures of it:", rows[:4] if rows is not None else "lookup failed")
            for r in (rows or []):
                if r[2] == "200":
                    f = get(f"{WB}/web/{r[0]}id_/{r[1]}"); fk = kind(f[1], f[4])
                    log("     capture", r[0], "->", f[0], fk, len(f[4])); found_file |= fk == "FILE"
                    if fk == "FILE": break
            # is the download server itself open?
            d = get(l, n=4096); dk = kind(d[1], d[4]); log("     live direct link:", d[0], dk, d[2][:80])
            count("live direct link " + dk)
    # 2. other captures of any form of this file's address
    if k:
        allrows = []
        for form in (f"mediafire.com/?{k}", f"mediafire.com/download/{k}*", f"mediafire.com/file/{k}*", f"mediafire.com/download.php?{k}"):
            rows = cdx(form, "&collapse=digest&limit=30" + ("&matchType=prefix" if form.endswith("*") else ""))
            if rows: allrows += rows
        good = [r for r in allrows if r[2] == "200" and "html" not in r[3]]
        log(f"   other captures: {len(allrows)} total, non-html 200: {good[:3]}")
        if good: count("non-html capture under page address")
        # 3. MediaFire's documented public API: file info and links, no session
        i = get(f"https://www.mediafire.com/api/1.5/file/get_info.php?quick_key={k}&response_format=json", n=20000)
        log("   api get_info:", i[0], i[4][:400].decode("latin-1", "replace"))
        g = get(f"https://www.mediafire.com/api/1.5/file/get_links.php?quick_key={k}&link_type=direct_download&response_format=json", n=20000)
        log("   api get_links direct:", g[0], g[4][:400].decode("latin-1", "replace"))
        try:
            dl = json.loads(g[4])["response"]["links"][0].get("direct_download")
        except Exception:
            dl = None
        if dl:
            count("api gave direct link")
            d = get(dl, n=4096); dk = kind(d[1], d[4]); log("     api direct link fetch:", d[0], dk, d[2][:80], d[3][:150])
            count("api direct link " + dk); found_file |= dk == "FILE"
        else:
            try: count("api: " + json.loads(g[4])["response"].get("message", "?")[:60])
            except Exception: count("api: no json")
    count("FILE reachable somehow" if found_file else "no file found")

log("\n## Tally"); [log(f"   {v:3} {k}") for k, v in sorted(tally.items(), key=lambda kv: -kv[1])]
os.makedirs("reports", exist_ok=True); open("reports/mfprobe.txt", "w").write("\n".join(out) + "\n")
b = os.environ.get("PUSH")
if b:
    subprocess.run(["git", "add", "reports/mfprobe.txt"], check=True)
    subprocess.run(["git", "commit", "-qm", "MediaFire probe report"], check=True)
    for i in range(4):
        if subprocess.run(["git", "pull", "-q", "--rebase", "origin", b]).returncode == 0 and subprocess.run(["git", "push", "-q", "origin", "HEAD:" + b]).returncode == 0: break
        time.sleep(10)
