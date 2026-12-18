import hashlib, json, os, re, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "customization-museum/0.1 (+https://github.com/melo-foundation/customization-museum)"
ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(ROOT, ".cache")


def get(url, cache=True, retries=3, timeout=60):
    """Return page text, or None on 404/410. Disk-cached."""
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest())
    if cache and os.path.exists(path):
        return open(path, encoding="utf-8").read()
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                text = r.read().decode("utf-8", "replace")
            os.makedirs(CACHE, exist_ok=True)
            open(path, "w", encoding="utf-8").write(text)
            return text
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None
            time.sleep(2 ** attempt)
        except Exception:
            time.sleep(2 ** attempt)
    raise RuntimeError(f"failed: {url}")


def pmap(fn, items, workers=8):
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(fn, items))


def load(name):
    p = os.path.join(ROOT, "data", name)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def save(name, obj):
    with open(os.path.join(ROOT, "data", name), "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, sort_keys=True)


_DRIVE = re.compile(r"^https?://(?:drive|docs)\.google\.com/(?:open\?(?:.*&)?id=|file/d/|uc\?(?:.*&)?id=)([\w-]{20,})")
_DROPBOX = re.compile(r"^https?://(?:www\.)?dropbox\.com/(s|sh|scl/fi)/")


def direct_file(url):
    """The address that hands over the file itself, for a download link that points at a file host's page
    (Google Drive, Dropbox), or None. Saving the page keeps only the host's viewer, not the file."""
    if not isinstance(url, str):
        return None
    m = _DRIVE.match(url)
    if m:
        return f"https://drive.usercontent.google.com/download?id={m.group(1)}&export=download"
    if _DROPBOX.match(url):
        parts = urllib.parse.urlsplit(url)
        q = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query) if k not in ("dl", "raw")] + [("dl", "1")]
        return urllib.parse.urlunsplit(parts._replace(scheme="https", netloc="www.dropbox.com", query=urllib.parse.urlencode(q)))
    return None


def resolved():
    """{entry id: url of the file itself} for entries whose download link is a page in front of the file (or who have
    none): found in saved copies of their pages (see devtools/resolve_dt.py), or read off MediaFire's page as it is
    fetched for a save (archive.py mediafire). Kept apart from data/ so a fresh scrape doesn't drop it."""
    p = os.path.join(ROOT, "resolved.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def save_resolved(obj):
    with open(os.path.join(ROOT, "resolved.json"), "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, sort_keys=True)
