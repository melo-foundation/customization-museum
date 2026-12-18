"""Resumable Wayback Machine archiver.

  python3 archive.py check [SHARDS SHARD BUDGET_S]  # record existing snapshots; parallel jobs each take one shard of the hosts
  python3 archive.py save [N] [W] [S] [SHARDS SHARD]  # Save Page Now for what is still missing: at most N urls, only urls
                                                    # containing S, only hosts in this shard (parallel jobs). W is unused
  python3 archive.py mediafire [N]     # MediaFire pages whose file has no copy: fetch the page, submit the file's link at once
  python3 archive.py stats
"""
import glob, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request, zlib
from lib import ROOT, UA, direct_file, load, pmap, resolved, save, save_resolved

STATE = "archive_state.json"
TRANSIENT = ("http 429", "http 502", "http 503", "URLError", "TimeoutError")
is_transient = lambda err: bool(err) and err.startswith(TRANSIENT)


def all_urls(kinds=None):
    """Every linked url outside archive.org. kinds: optional dict filled with url -> (kind, page url of the same entry)."""
    urls = {}
    found = resolved()
    for f in sorted(glob.glob("data/*.json")):
        if f.endswith(STATE):
            continue
        for e in json.load(open(f, encoding="utf-8")):
            for k in ("page", "download", "preview"):
                # files already hosted on archive.org (Wayback copies, archive.org items) need no snapshot
                if e.get(k) and not host_of(e[k]).endswith("archive.org"):
                    urls[e[k]] = None
                    if kinds is not None:
                        kinds.setdefault(e[k], (k, e.get("page")))
            # a download link to a file host's page (Google Drive, Dropbox): the address that gives the file itself;
            # or the file's own link found in a saved copy of the entry's page (resolved.json)
            d = direct_file(e.get("download")) or found.get(e.get("id"))
            if d:
                urls[d] = None
                if kinds is not None:
                    kinds.setdefault(d, ("download", e.get("page")))
            # the only file link some sources have is a mirror kept in extra (themexp's filesubmit.com copies,
            # windowsthemesfree's deviantART pages): treat it as the download
            m = (e.get("extra") or {}).get("Mirror")
            if not e.get("download") and isinstance(m, str) and m.startswith("http") and not host_of(m).endswith("archive.org"):
                urls[m] = None
                if kinds is not None:
                    kinds.setdefault(m, ("download", e.get("page")))
    return list(urls)


def call(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(req, timeout=timeout)


# CDX lookups: Internet Archive staff put the limit at about 60 a minute per IP, and ignoring 429s brings an
# hour-long firewall block. Each lookup job keeps to CDX_GAP seconds between requests; archive-check runs 2 jobs,
# so about 48 a minute in total.
CDX_GAP = 2.5
_last_cdx = [0.0]


def cdx_call(q, timeout):
    wait = _last_cdx[0] + CDX_GAP - time.time()
    if wait > 0:
        time.sleep(wait)
    _last_cdx[0] = time.time()
    try:
        return call(q, timeout)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            time.sleep(60)
        raise


# The Wayback Machine's address; tests point it at a local server
WB = os.environ.get("WAYBACK", "https://web.archive.org")


# Playing captures back is limited harder than CDX lookups. Trials on 15 Dec 2026: at one request every 2.5 s
# archive.org refused connections from the runner within a minute; at one every 6 s, after about 50 checks.
# So 6 a minute, and a 5-minute pause whenever it refuses.
PLAYBACK_GAP = 10
REFUSED_PAUSE = 300


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_noredirect = urllib.request.build_opener(_NoRedirect)


# A site's "checking your browser" page (Cloudflare and the like), which Save Page Now sometimes captures in place
# of the page or file. Seen in December 2026 saves of MediaFire file pages.
BOT_CHECK = re.compile(rb"<title>\s*(just a moment(\.\.\.|\xe2\x80\xa6|&hellip;)?|attention required! \| cloudflare|ddos-guard)\s*</title>"
                       rb"|<title>\s*checking your browser|cf-chl-|_cf_chl_opt", re.I)


def follow(url, ts):
    """What the site's file link (web/<ts>id_/<url>) gives a visitor, following redirects hop by hop:
    'file' (not html), 'html' (a login page, landing page or error page in place of the file), 'blocked' (the site's
    bot check was captured instead), 'missing' (the Wayback Machine has no capture at the end of the chain), or None
    when it couldn't tell (try again later).
    Paced with the CDX lookups, so a check job keeps to the same request rate."""
    # some stored urls hold spaces or control characters, which urllib refuses
    url = re.sub(r"[\x00-\x20\x7f]", lambda m: "%%%02X" % ord(m.group()), url)
    link = f"{WB}/web/{ts}id_/{url}"
    follow.err = None  # why it couldn't tell, for the run's log
    for _ in range(6):
        wait = _last_cdx[0] + PLAYBACK_GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_cdx[0] = time.time()
        try:
            with _noredirect.open(urllib.request.Request(link, headers={"User-Agent": UA}), timeout=60) as r:
                head = r.read(4096)
                ctype = r.headers.get("Content-Type", "").lower()
                if "html" in ctype or head.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
                    return "blocked" if BOT_CHECK.search(head) else "html"
                return "file"
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                link = urllib.parse.urljoin(link, re.sub(r"[\x00-\x20\x7f]", lambda m: "%%%02X" % ord(m.group()), e.headers["Location"]))
                continue
            if e.code in (403, 404, 503) and BOT_CHECK.search(e.read(4096) if e.fp else b""):
                return "blocked"  # the capture is the site's bot check, replayed with its own status
            if e.code == 404:
                return "missing"
            if e.code == 429:
                time.sleep(60)
            follow.err = f"http {e.code}"
            return None
        except Exception as e:
            follow.err = f"{type(e).__name__} {e}"[:100]
            return None
    follow.err = "too many redirects"
    return None


def vet_due(u, kinds, state):
    """A capture not yet confirmed to hold what the site promises. Downloads: every one, since a capture can be a
    redirect whose target was never saved, or a login page. Pages and previews: only captures our own Save Page Now
    jobs reported, which before 15 Dec 2026 were recorded under the submitted url while archive.org filed them
    under the url the redirects ended at."""
    s = state.get(u) or {}
    if not s.get("ts") or s["ts"] == "2" or s.get("vetted"):
        return False
    if kinds.get(u, ("",))[0] == "download":
        return True
    return bool(s.get("saved")) and not s.get("u") and time.time() - s["saved"] > 2 * 86400


def good_capture(url, kind):
    """(timestamp, original url) of the newest capture of url that is the thing itself: a 200 that isn't a web
    page for a download, any 200 for a page or preview. None when there is none, False when the lookup failed. Lookups
    elsewhere take the first capture, which for a download is often a redirect whose target was never saved, while
    a later capture holds the file."""
    # "-" is a duplicate ("revisit"): archive.org keeps one copy of identical files and points later captures at it
    q = f"{WB}/cdx/search/cdx?url={urllib.parse.quote(url, safe='')}&output=json&fl=timestamp,original,mimetype&filter=!statuscode:[345]..&limit=-1"
    if kind == "download":
        q += "&filter=!mimetype:text/html"
    try:
        with cdx_call(q, 60) as r:
            rows = json.load(r) if r.length != 0 else []
    except json.JSONDecodeError:
        rows = []
    except Exception:
        return False
    return tuple(rows[-1]) if len(rows) > 1 else None  # (ts, original, mimetype)


def vet(u, state, kind="download"):
    s = state[u]
    got = follow(s.get("u") or u, s["ts"])
    if got == "file" or got == "html" and kind != "download":
        s["vetted"] = got
        return got
    if got not in ("html", "blocked", "missing"):
        return got
    # the capture we link isn't the file (or isn't there): use a capture that is, before giving up on it
    better = good_capture(u, kind)
    if better is False:
        return None  # couldn't look: leave it for the next run
    if better and better[0] != s["ts"]:
        ts, orig, mime = (tuple(better) + ("",))[:3]
        # "was": the ts main still has, so merge() takes this over it. A duplicate's type isn't listed, so it is
        # left unvetted and the next run follows it
        vetted = {} if mime == "warc/revisit" else {"vetted": "file" if kind == "download" else "html"}
        state[u] = {"ts": ts, "was": s["ts"], **vetted,
                    **({"u": orig} if orig != u else {}), **({"saved": s["saved"]} if s.get("saved") else {})}
        return "replaced"
    if got in ("html", "blocked"):
        s["vetted"] = got
    else:
        # nothing there: back in the save queue (merge() honours "lost" over the older ts on main)
        state[u] = {"ts": None, "lost": s["ts"], **({"fails": s["fails"]} if s.get("fails") else {})}
    return got


def vet_many(urls, state, kinds, deadline, log=None):
    """vet() each url until the deadline. Pauses when archive.org refuses connections, and stops after three refusals
    in a row: a later run carries on. log(url, result, seconds) is called for each url. Returns the tally."""
    tally, refused = {}, 0
    for i, u in enumerate(urls, 1):
        if time.time() > deadline:
            print("time budget reached", flush=True)
            break
        t = time.time()
        got = vet(u, state, kinds.get(u, ("download",))[0])
        err = str(getattr(follow, "err", None) or "")
        # "unsure: http 503" and the like: why a capture is left for the next run
        got = got or "unsure: " + (err or "lookup failed")[:40]
        tally[got] = tally.get(got, 0) + 1
        if log:
            log(u, got, round(time.time() - t, 1))
        if "refused" in err or "timed out" in err:
            refused += 1
            if refused >= 3:
                print("archive.org keeps refusing connections, leaving the rest for the next run", flush=True)
                break
            time.sleep(REFUSED_PAUSE)
        elif not got.startswith("unsure"):
            refused = 0
        if i % 100 == 0:
            save(STATE, state)
            print("vetted", i, tally, flush=True)
    save(STATE, state)
    print("vetted:", tally, flush=True)
    return tally


def snapshot_ts(url):
    m = re.search(r"/web/(\d{14})", url)
    return m.group(1) if m else None


def spn(url):
    """Anonymous Save Page Now. Returns (timestamp|None, error|None)."""
    try:
        with call("https://web.archive.org/save/" + url) as r:
            ts = snapshot_ts(r.headers.get("Content-Location", "")) or snapshot_ts(r.geturl())
            return (ts, None) if ts else (None, "no snapshot header")
    except urllib.error.HTTPError as e:
        return None, f"http {e.code}"
    except Exception as e:
        return None, type(e).__name__


def norm(url):
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower().removeprefix("www.")
    return host + u.path.lower().rstrip("/") + ("?" + u.query if u.query else "")


def host_of(url):
    return (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")


def cdx_host(host):
    """{normalized url: (timestamp, original url)}: first 2xx/3xx capture of every URL on a host (download links are redirects)."""
    found, key = {}, None
    while True:
        q = f"https://web.archive.org/cdx/search/cdx?url={host}/*&output=json&fl=timestamp,original&filter=statuscode:[23]..&collapse=urlkey&limit=50000&showResumeKey=true"
        if key:
            q += "&resumeKey=" + urllib.parse.quote(key)
        # a listing the CDX server can't produce in time rarely succeeds on retry: give up fast, check() falls back per url
        for attempt in range(3):
            try:
                with cdx_call(q, 90) as r:
                    rows = json.load(r)
                break
            except Exception:
                time.sleep(10 * 2 ** attempt)
        else:
            raise RuntimeError("cdx failed for " + host)
        key = None
        if len(rows) > 1 and rows[-2] == []:
            key = rows[-1][0]
            rows = rows[:-2]
        for ts, orig in rows[1:]:
            found.setdefault(norm(orig), (ts, orig))
        print(host, len(found), flush=True)
        if not key:
            return found


def cdx_urls(urls):
    """Same result shape as cdx_host, one lookup per url: for shared hosts (image CDNs, GitHub, Google Drive) where
    listing every capture of the host would take hours for a handful of our urls."""
    found = {}
    for u in urls:
        q = f"{WB}/cdx/search/cdx?url={urllib.parse.quote(u, safe='')}&output=json&fl=timestamp,original&filter=!statuscode:[45]..&limit=1"
        for attempt in range(4):
            try:
                with cdx_call(q, 60) as r:
                    rows = json.load(r) if r.length != 0 else []
                break
            except json.JSONDecodeError:
                rows = []
                break
            except Exception:
                time.sleep(5 * 2 ** attempt)
        else:
            rows = []
        for ts, orig in rows[1:2]:
            found[norm(u)] = (ts, orig)
    return found


# hosts we have this many urls on or more are listed whole; below it, each url is looked up on its own.
# Shared hosts (CDNs, code and file hosts) are always looked up per url: their full listings run to millions.
HOST_LISTING = 300
SHARED = re.compile(r"(^|\.)(google|googleusercontent|githubusercontent|github|gstatic|imgur|dropbox|mediafire|sourceforge|deviantart|photobucket|tinypic|imageshack|blogspot|wordpress|wikia|fandom|archive)\.(com|org|net|io|us)$")


def requeue_opened(urls, kinds, state):
    """Downloads on an OPENED host whose capture predates the opening (a sign-in page, then) go back in the save queue:
    'lost' makes merge() take this over the capture still recorded on main. One we saved ourselves is left to vet().
    Returns how many."""
    n = 0
    for u in urls:
        s = state.get(u) or {}
        before = OPENED.get(host_of(u))
        if before and kinds.get(u, ("",))[0] == "download" and s.get("ts") and s["ts"] != "2" and s["ts"] < before and not s.get("saved"):
            state[u] = {"ts": None, "lost": s["ts"], **({"fails": s["fails"]} if s.get("fails") else {})}
            n += 1
    return n


def check(shards=1, shard=0, budget=float("inf")):
    """Look up urls on the Wayback Machine. shards/shard: only hosts whose crc32 % shards == shard (parallel jobs);
    budget: seconds after which no new host or 200-url chunk is started."""
    start = time.time()
    state = load(STATE)
    mine = lambda u: zlib.crc32(host_of(u).encode()) % shards == shard
    kinds = {}
    urls = [u for u in all_urls(kinds) if mine(u)]
    requeued = requeue_opened(urls, kinds, state)
    if requeued:
        print(requeued, "sign-in page captures requeued: the host now serves the file", flush=True)
        save(STATE, state)
    # urls never looked up come first; then missing urls that saw a failed save (a save that timed out
    # on our side sometimes finished on archive.org's side). Each host is saved as it completes, so a
    # run cut short by the step timeout still keeps what it found.
    new = [u for u in urls if u not in state]
    retry = [u for u in urls if u in state and not state[u].get("ts") and (state[u].get("err") or state[u].get("sent") or preview_due(u, kinds, state))]
    print(len(new), "new urls,", len(retry), "to recheck", flush=True)
    vets = [u for u in urls if vet_due(u, kinds, state)]
    for todo in (new, retry):
        hosts = {}
        for u in todo:
            hosts.setdefault(host_of(u), []).append(u)
        for host, us in sorted(hosts.items(), key=lambda kv: len(kv[1])):
            if time.time() - start > budget:
                print("time budget reached", flush=True)
                break
            listing = len(us) >= HOST_LISTING and not SHARED.search(host)
            found = None
            if listing:
                try:
                    found = cdx_host(host)
                except Exception as e:
                    print(host, len(us), "urls, listing failed:", e, "- checking url by url", flush=True)
            # per-url lookups are slow for big hosts: record and save every 200 so a run cut short keeps them
            for i in range(0, len(us), len(us) if found is not None else 200):
                if found is None and time.time() - start > budget:
                    break
                part = us[i : i + 200] if found is None else us
                got = found if found is not None else cdx_urls(part)
                for u in part:
                    if norm(u) in got:
                        ts, orig = got[norm(u)]
                        # keep when we sent it ourselves: previews of pages we saved get rechecked (preview_due)
                        mine_at = (state.get(u) or {}).get("saved") or (state.get(u) or {}).get("sent")
                        state[u] = {"ts": ts, **({"u": orig} if orig != u else {}), **({"saved": mine_at} if mine_at else {})}
                    else:
                        state.setdefault(u, {"ts": None})
                        if preview_due(u, kinds, state):
                            state[u]["pagechecked"] = 1
                save(STATE, state)
            print(host, len(us), "urls,", sum(1 for u in us if state.get(u, {}).get("ts")), "captured", flush=True)
    # then confirm captures hold the file (downloads) or exist at all (our own saves), whatever time is left
    print(len(vets), "captures to vet", flush=True)
    vet_many(vets, state, kinds, start + budget)
    stats()


def keys():
    p = os.path.join(ROOT, ".archive-keys")
    return open(p).read().strip() if os.path.exists(p) else None


def preview_due(u, kinds, state):
    """A preview still missing whose page we saved, not rechecked since: Save Page Now captures the images a page
    shows along with it, so the preview often needs no submit of its own."""
    kind, page = kinds.get(u, (None, None))
    if kind != "preview" or not page or not (state.get(page) or {}).get("ts") or not state[page].get("saved"):
        return False
    return not state[u].get("pagechecked")


# Save Page Now refusals (status_ext), from its API docs. Gone for good: stop sending the url.
PERMANENT = ("error:invalid-host-resolution", "error:not-found", "error:blocked-url", "error:invalid-url-syntax",
             "error:no-access", "error:unauthorized", "error:filesize-limit", "error:url-crawler-trap",
             "error:method-not-allowed", "error:too-many-redirects", "error:ftp-access-denied")
# Ours or archive.org's limits, or a busy moment: try again later without counting a failure.
BUSY = ("error:user-session-limit", "error:too-many-requests", "error:too-many-daily-captures", "error:service-unavailable",
        "error:no-browsers-available", "error:overloaded", "error:celery", "error:bandwidth-limit-exceeded",
        "error:cannot-fetch", "error:soft-time-limit-exceeded", "error:proxy-error", "error:internal-server-error",
        "error:gateway-timeout", "error:bad-gateway", "error:read-timeout", "error:browsing-timeout")
# A host whose name no longer resolves: after this many in one run, the rest of its urls wait for the next run.
DEAD_HOST_AFTER = 5


def outcome(status_ext):
    s = status_ext or ""
    if s.startswith(PERMANENT):
        return "permanent"
    if s.startswith(BUSY):
        return "busy"
    return "failed"


def record_error(s, err):
    """Note a refusal or failed capture on a state entry. Returns 'permanent', 'busy' or 'failed'."""
    s["err"] = err
    kind = "busy" if is_transient(err) else outcome(err.removeprefix("refused ").removeprefix("failed "))
    if kind == "permanent":
        s["fails"] = 3
    elif kind == "failed":
        s["fails"] = s.get("fails", 0) + 1
    return kind


def post(path, data, auth, timeout=20):
    h = {"User-Agent": UA, "Accept": "application/json", "Authorization": "LOW " + auth}
    req = urllib.request.Request("https://web.archive.org" + path, urllib.parse.urlencode(data).encode(), h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def spn2(url, auth, file=False, timeout=20):
    """Submit one url to authenticated Save Page Now without waiting for the capture. Returns (job id|None, error|None);
    poll_jobs reads the outcome later in the run, and the next check finds the capture."""
    try:
        # direct files: a plain GET, the cheapest capture (no HEAD request, no headless browser)
        body = post("/save", {"url": url, "skip_first_archive": 1, **({"force_get": 1} if file else {})}, auth, timeout)
        if body.get("job_id"):
            return body["job_id"], None
        # refusals come back as 200 with a message (unreachable host, blocked url, daily limit...)
        return None, "refused " + str(body.get("status_ext") or body.get("message") or body)[:100]
    except urllib.error.HTTPError as e:
        return None, f"http {e.code}"
    except urllib.error.URLError as e:
        return None, f"URLError {e.reason}"
    except Exception as e:
        return None, f"{type(e).__name__} {e}"[:120]


def poll_jobs(jobs, state, auth):
    """Read what became of submitted captures, in one request for many jobs (archive.org keeps them about an hour).
    Without this a capture that failed on archive.org's side (a dead host, a 404) looks like a pending one and is
    sent again every day for ever. Returns the jobs still pending."""
    if not jobs:
        return {}
    try:
        body = post("/save/status", {"job_ids": ",".join(jobs)}, auth, timeout=60)
    except Exception as e:
        print("status check failed:", type(e).__name__, e, flush=True)
        return jobs
    rows = body if isinstance(body, list) else [body]
    left = dict(jobs)
    done = ok = gone = 0
    for r in rows:
        job = r.get("job_id")
        u = left.get(job)
        if not u or r.get("status") == "pending":
            continue
        del left[job]
        done += 1
        s = state.setdefault(u, {"ts": None})
        if r.get("status") == "success" and r.get("timestamp"):
            s.update(ts=r["timestamp"], saved=int(time.time()))
            # original_url is the url after redirects, and the capture is filed under it: the site must link that
            final = r.get("original_url")
            if final and final != u:
                s["u"] = final
            else:
                s.pop("u", None)
            for k in ("vetted", "lost", "was"):
                s.pop(k, None)
            for k in ("err", "fails", "job"):
                s.pop(k, None)
            ok += 1
        elif r.get("status") == "error":
            if record_error(s, "failed " + str(r.get("status_ext") or "error:other")) == "permanent":
                gone += 1
    print(f"-- status of {len(jobs)} jobs: {ok} saved, {done - ok} failed ({gone} gone for good), {len(left)} pending", flush=True)
    return left


def merge(path):
    """Copy snapshots found in another state file into ours (CI: ours is fresh from origin)."""
    state, theirs = load(STATE), json.load(open(path, encoding="utf-8"))
    for u, s in theirs.items():
        ours = state.get(u)
        # what a MediaFire page said about its file (mediafire()) travels with the page's entry whatever else
        # changed on main meanwhile: a run adds one of these and nothing else to an entry that has a capture
        if ours:
            for k in ("gone", "tries"):
                if s.get(k) and (ours.get(k) is None or k == "tries" and s["tries"] > ours["tries"]):
                    ours[k] = s[k]
        # a capture this run found missing beats the same capture still recorded on main
        if s.get("lost") and ours and ours.get("ts") == s["lost"]:
            state[u] = s
            continue
        if s.get("was") and ours and ours.get("ts") == s["was"]:
            state[u] = s
            continue
        if s.get("vetted") and ours and ours.get("ts") == s.get("ts"):
            ours["vetted"] = s["vetted"]
            continue
        if ours is None or s.get("ts") and not ours.get("ts"):
            state[u] = s
        elif not ours.get("ts"):
            # parallel jobs: keep the furthest progress of each field (submit time, failure count, last error)
            for k, v in s.items():
                if k in ("sent", "fails"):
                    ours[k] = max(ours.get(k, 0), v)
                elif k == "pagechecked" or ours.get(k) is None:
                    ours[k] = v
    save(STATE, state)


# archive.org drops connections from an IP that submits faster than it allows (on GitHub runners: the 3rd submit within
# about 20 s), and the block lasts about two minutes. Pace under that and adapt: slow down after a block, come back
# down to the floor after a clean stretch. Authenticated accounts may make 7 captures a minute in total.
# Two runners at 20 s or more each keep the total at 6 captures a minute or fewer.
GAP_START, GAP_MIN, GAP_MAX = 20, 20, 300
COOLDOWN = 150       # after a 429 or dropped connection: archive.org is throttling us
# After a block archive.org lets a submit through once COOLDOWN has passed. Runs up to 15 Dec 2026 then kept the gap
# at 100 to 160 s for hours, though blocks came only about once in 20 submits: about 100 submits per runner per run.
# Now the gap grows by half on a block and shrinks by a fifth after every 5 clean submits, and the cooldown grows
# while blocks keep coming close together.
class Pacer:
    def __init__(self):
        self.gap, self.streak, self.blocks = GAP_START, 0, 0

    def after(self, blocked):
        """Seconds to wait after a submit (blocked: archive.org throttled or dropped it)."""
        if blocked:
            self.gap, self.streak = min(GAP_MAX, max(30, self.gap * 1.5)), 0
            self.blocks = min(self.blocks + 1, 4)
            return COOLDOWN * self.blocks
        self.streak += 1
        if self.streak % 5 == 0:
            self.gap = max(GAP_MIN, self.gap * 0.8)
        if self.streak % 10 == 0:
            self.blocks = max(0, self.blocks - 1)
        return self.gap
RESUBMIT_AFTER = 86400  # a submitted url isn't sent again for a day; check picks up its capture meanwhile
POLL_EVERY = 25      # submits between status checks
RANK = {"page": 0, "download": 0, "preview": 1}
# Hosts whose downloads only work signed in: Save Page Now would capture the login page, so their downloads aren't
# submitted (pages and previews still are). None at present: wincustomize.com was listed here from 15 Dec 2026 on
# the strength of its "please sign in" banner, but /explore/<cat>/<id>/download hands the file to anyone (our saves
# of 10 and 11 Dec 2026, and one on 18 Dec 2026, are zip files), so it moved to OPENED.
LOGIN_WALLED = set()
# Hosts that needed a sign-in for downloads and no longer do: host -> the start of the timestamp of a capture made
# since. wincustomize.com: /download redirected guests to a sign-in page until 2022 at least (its captures of
# 2010-2022 are 302s to it) and since 10 Dec 2026 at latest serves the file. check() puts such captures back in the
# save queue rather than leave them counted as the file.
OPENED = {"wincustomize.com": "2026"}
# MediaFire's file links (downloadNNNN.mediafire.com/...) carry a token that expires within the hour; mediafire()
# submits a fresh one straight off the page, so save leaves them alone: a link from an earlier run would only
# capture the host's "link expired" page
EXPIRING = re.compile(r"^download\d+\.mediafire\.com$")


def queue_order(want, kinds, state):
    # pages and downloads together, then previews; one host and kind at a time, in turn, untried urls before ones
    # that already failed: a slow or throttled host can't hold the whole queue. Downloads used to wait until every
    # page was saved, which at the rate archive.org allows left the files for last.
    queues = {}
    for u in sorted(want, key=lambda u: (bool(state[u].get("err")), state[u].get("fails", 0))):
        kind = kinds[u][0]
        queues.setdefault((RANK.get(kind, 1), kind, host_of(u)), []).append(u)
    todo = []
    for rank in sorted({r for r, _, _ in queues}):
        qs = [q for (r, _, _), q in queues.items() if r == rank]
        todo += [q[i] for i in range(max(map(len, qs))) for q in qs if i < len(q)]
    return todo


def save_missing(limit, workers=1, match="", shards=1, shard=0):
    state = load(STATE)
    auth = keys()
    now = time.time()
    kinds = {}
    mine = lambda u: zlib.crc32(host_of(u).encode()) % shards == shard
    # only urls a lookup has confirmed missing (in state, no snapshot): unchecked ones may already be archived.
    # A preview whose page is not saved yet waits: saving the page usually saves the image with it.
    want = [u for u in all_urls(kinds) if u in state and state[u].get("ts") is None and state[u].get("fails", 0) < 3 and match in u
            and now - state[u].get("sent", 0) > RESUBMIT_AFTER and mine(u)
            and not (kinds[u][0] == "preview" and kinds[u][1] in state and not state[kinds[u][1]].get("ts"))
            and not (kinds[u][0] == "download" and host_of(u) in LOGIN_WALLED) and not EXPIRING.match(host_of(u))]
    todo = queue_order(want, kinds, state)[:limit]
    print(len(todo), "urls this run,", "authenticated" if auth else "anonymous", flush=True)
    sent = refused = throttled = 0
    pace, jobs, dead, since_poll = Pacer(), {}, {}, 0
    for n, u in enumerate(todo, 1):
        host = host_of(u)
        if dead.get(host, 0) >= DEAD_HOST_AFTER:
            continue
        s = state.setdefault(u, {"ts": None})
        if auth:
            job, err = spn2(u, auth, kinds[u][0] in ("download", "preview"))
        else:
            ts, err = spn(u)
            job = None
            if ts:
                s.update(ts=ts, saved=int(time.time()))
        if job:
            s.update(sent=int(time.time()), job=job)
            s.pop("err", None)
            jobs[job] = u
            since_poll += 1
            sent += 1
        elif err:
            kind = record_error(s, err)
            if kind == "busy":
                throttled += 1
            else:
                refused += 1
                if "invalid-host-resolution" in err:
                    dead[host] = dead.get(host, 0) + 1
                    if dead[host] == DEAD_HOST_AFTER:
                        print("host no longer resolves, skipping it this run:", host, flush=True)
        print(job or err or "saved", u, flush=True)
        time.sleep(pace.after(is_transient(err)))
        # poll once per POLL_EVERY new submits, not on every submit while old jobs are still pending
        if auth and since_poll >= POLL_EVERY:
            jobs, since_poll = poll_jobs(jobs, state, auth), 0
            time.sleep(pace.gap)
        if n % 20 == 0:
            save(STATE, state)
            print(f"-- {n}/{len(todo)}: {sent} submitted, {refused} refused, {throttled} throttled, gap {pace.gap:.0f}s", flush=True)
    if auth and jobs:
        time.sleep(120)  # let the last captures finish
        poll_jobs(jobs, state, auth)
    save(STATE, state)
    print(f"done: {sent} submitted, {refused} refused, {throttled} throttled", flush=True)


# MediaFire: a download link is a page whose Download button holds the file's own address, on a host that hands the
# file to anyone who asks (no cookie, no referer) but only for a short while: the address carries a token that
# expires. Checked 18 Dec 2026: a token 19 days old (in a Wayback capture of the page) redirected to the host's
# "link expired" page; one 6 minutes old still served the file. So the page is fetched and the button's address
# submitted to Save Page Now at once, and recorded in resolved.json as the file's link (build.py swaps it in);
# check() then vets the capture like any other download's. A page's verdict on its own file is kept on the page's
# state entry: gone (a 404, or a file MediaFire blocks as malware) and tries (fetch-and-save attempts so far).
MEDIAFIRE = re.compile(r"^https?://(www\.)?mediafire\.com/", re.I)
BUTTON = re.compile(rb"""<a\b[^>]*\bid=["']downloadButton["'][^>]*>""", re.I)  # attribute order varies
HREF = re.compile(rb"""\bhref=(["'])(.*?)\1""", re.I)
MF_TRIES = 3
# the legacy ?KEY link, which redirects to /file/KEY/name: on GitHub's runners every one of these came back 403
# (18 Dec 2026) while /file/KEY/name/file and /download/KEY/name of the same files were served. The name in the
# path is cosmetic, so the page is asked for in the modern form.
MF_LEGACY = re.compile(r"^https?://(?:www\.)?mediafire\.com/\?([\w-]+)", re.I)


def mf_page(url):
    return f"https://www.mediafire.com/file/{MF_LEGACY.match(url).group(1)}/x/file" if MF_LEGACY.match(url) else url


def mf_link(html):
    """The file's own address from the Download button of a MediaFire page (html: bytes), or None."""
    m = BUTTON.search(html)
    h = HREF.search(m.group()) if m else None
    return h.group(2).decode("utf-8", "replace").replace("&amp;", "&") if h else None


def mf_resolve(page):
    """(link, None): the file's own address, from the Download button of the MediaFire page fetched now.
    (None, why) when there is none: 'gone' or 'blocked' are MediaFire's verdict on the file (final); anything
    else (a bot check, a timeout, no button found) is a reason to try again next run."""
    try:
        with call(mf_page(page), timeout=60) as r:
            html = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None, "gone"
        if BOT_CHECK.search(e.read(4096) if e.fp else b""):  # the site's "checking your browser" page, with its own status
            return None, "bot check"
        return None, f"http {e.code}"
    except Exception as e:
        return None, f"{type(e).__name__} {e}"[:80]
    link = mf_link(html)
    if link:
        return link, None
    if b"MalwareAdvisory" in html:
        return None, "blocked"
    if BOT_CHECK.search(html):
        return None, "bot check"
    return None, "no download button"


def mf_due(page, found, state, now, eid):
    """A MediaFire page whose file has no saved copy: nothing resolved for it yet, or the link resolved before
    (dead by now) has no capture that vetting confirmed, or has a capture that is a web page. Not before the
    resubmit window, so check() gets to find and vet a capture first."""
    s = state.get(page) or {}
    if s.get("gone") or s.get("tries", 0) >= MF_TRIES:
        return False
    d = found.get(eid)
    if not d:
        return True
    t = state.get(d) or {}
    return not (t.get("ts") and t.get("vetted") not in ("html", "blocked")) and now - t.get("sent", 0) > RESUBMIT_AFTER


def mediafire(limit=10**9):
    """Fetch each MediaFire page whose file has no saved copy and submit the file's own link to Save Page Now at
    once, since the link expires. resolved.json gets entry id -> link (build.py and check() take it from there) and
    the state records the submit; a later run fetches a fresh link for any that came to nothing."""
    state, found = load(STATE), resolved()
    auth = keys()
    now = time.time()
    todo = []
    for f in sorted(glob.glob("data/*.json")):
        if f.endswith(STATE):
            continue
        for e in json.load(open(f, encoding="utf-8")):
            if isinstance(e.get("download"), str) and MEDIAFIRE.match(e["download"]) and mf_due(e["download"], found, state, now, e["id"]):
                todo.append((e["id"], e["download"]))
    todo = todo[:limit]
    print(len(todo), "MediaFire files to fetch and save,", "authenticated" if auth else "anonymous", flush=True)
    pace, jobs, sent = Pacer(), {}, 0
    for eid, page in todo:
        link, why = mf_resolve(page)
        if why in ("gone", "blocked"):
            state.setdefault(page, {"ts": None})["gone"] = why
            print(why, page, flush=True)
            save(STATE, state)
            continue
        if not link:
            print(why, page, flush=True)  # a moment's failure: next run
            continue
        found[eid] = link  # a later run with a fresh link replaces it
        s = state.setdefault(page, {"ts": None})
        d = state.setdefault(link, {"ts": None})
        job = ts = err = busy = None
        if auth:
            # the link stays good for a while yet, so a submit archive.org didn't answer gets one more try after the
            # cooldown (in the runs of 18 Dec 2026, beside the save jobs, every failure was this timeout)
            for attempt in range(2):
                job, err = spn2(link, auth, file=True, timeout=90)
                if job or not is_transient(err):
                    break
                time.sleep(pace.after(True))
            if job:
                d.update(sent=int(time.time()), job=job)
                d.pop("err", None)
                jobs[job] = link
                sent += 1
            elif err:
                busy = record_error(d, err) == "busy"
            print(job or err, link, flush=True)
        else:
            ts, err = spn(link)
            busy = bool(err) and is_transient(err)
            if ts:
                d.update(ts=ts, saved=int(time.time()))
                sent += 1
            print(ts or err, link, flush=True)
        if not busy:
            s["tries"] = s.get("tries", 0) + 1  # a submit, or an outright refusal: a fresh link would fare no better
        save(STATE, state)
        save_resolved(found)
        time.sleep(pace.after(is_transient(err)))
    if auth and jobs:
        time.sleep(120)  # let the captures finish
        poll_jobs(jobs, state, auth)
    save(STATE, state)
    gone = sum(1 for _, p in todo if (state.get(p) or {}).get("gone"))
    print(f"done: {sent} submitted, {gone} gone", flush=True)
    stats()


def stats():
    state = load(STATE)
    have = sum(1 for s in state.values() if s.get("ts"))
    vetted = {}
    for v in state.values():
        if v.get("vetted"):
            vetted[v["vetted"]] = vetted.get(v["vetted"], 0) + 1
    lost = sum(1 for v in state.values() if v.get("lost") and not v.get("ts"))
    print(f"{have}/{len(state)} urls have a snapshot, {len(all_urls()) - len(state)} unchecked; vetted {vetted}, {lost} lost and requeued")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stats"
    {"check": lambda: check(*(int(a) for a in sys.argv[2:4]), *(float(a) for a in sys.argv[4:5])), "save": lambda: save_missing(int(sys.argv[2]) if len(sys.argv) > 2 else 10**9, int(sys.argv[3]) if len(sys.argv) > 3 else 4, sys.argv[4] if len(sys.argv) > 4 else "", *(int(a) for a in sys.argv[5:7])), "mediafire": lambda: mediafire(int(sys.argv[2]) if len(sys.argv) > 2 else 10**9), "stats": stats, "merge": lambda: merge(sys.argv[2])}[cmd]()
