"""Read-only probe of file hosts and the Wayback Machine, to plan better saving. Prints a report to reports/probe.txt
and pushes it to the branch it ran on. Saves nothing to the Wayback Machine."""
import json, os, re, time, urllib.parse, urllib.request
UA = "Mozilla/5.0 (X11; Linux x86_64) customization-museum probe"
out = []
def log(*a):
    line = " ".join(str(x) for x in a)
    print(line, flush=True)
    out.append(line)

def get(url, n=4000, timeout=40):
    time.sleep(6)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(n)
            return r.status, r.headers.get("Content-Type", ""), r.headers.get("Content-Disposition", ""), r.geturl(), body
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), "", url, e.read(n) if e.fp else b""
    except Exception as e:
        return None, type(e).__name__ + " " + str(e)[:80], "", url, b""

def show(label, url, n=4000, grep=None):
    st, ct, cd, final, body = get(url, n)
    log(f"## {label}\n   {url}\n   -> {st} {ct} {cd[:80]} final={final[:150]} len={len(body)} head={body[:60]!r}")
    if grep and body:
        for m in sorted(set(re.findall(grep, body.decode('latin-1'))))[:12]:
            log("   link:", m[:200])
    return body

WB = "https://web.archive.org"
def cdx(q, label):
    st, ct, cd, final, body = get(f"{WB}/cdx/search/cdx?{q}", 200000, 90)
    rows = body.decode("latin-1").splitlines() if body else []
    log(f"## CDX {label}: {st} {len(rows)} rows\n   " + "\n   ".join(rows[:15]))

# live hosts
show("filesubmit live", "http://www.filesubmit.com/dl.php?www.themexp.org+themexp+100058.zip")
show("themexp live", "http://www.themexp.org/")
for i in ("17Mq37uVdZFWP2cbdY-IkfUVyGP1Sx8-B", "1bnEdObxp74zaPcDlnvB4IhANlDg-polB"):
    show("drive open page", f"https://drive.google.com/open?id={i}")
    show("drive direct", f"https://drive.usercontent.google.com/download?id={i}&export=download")
    show("drive uc", f"https://drive.google.com/uc?export=download&id={i}")
show("dropbox dl=1", "https://www.dropbox.com/s/7auyjhq3338bklo/MSN%204.6%20Skin%20For%20WLM%202009.rar?dl=1")
show("mediafire live", "https://www.mediafire.com/?bwhz2iumxb41f8u", 200000, r'https?://download\d*\.mediafire\.com/[^"\'<> ]+')
show("desktopthemes live", "http://desktopthemes.co/?attachment_id=10002", 200000, r'https?://[^"\'<> ]*wp-content/uploads/[^"\'<> ]+')
# what the Wayback Machine already holds
show("desktopthemes attachment capture", f"{WB}/web/20140802223102id_/http://desktopthemes.co/?attachment_id=10002", 300000, r'https?://[^"\'<> ]*wp-content/uploads/[^"\'<> ]+\.(?:zip|rar|7z|exe|msstyles|theme|themepack)')
show("themexp preview capture", f"{WB}/web/20070507155554id_/http://www.themexp.org:80/preview.php?mid=100058&type=icon&view=date&page=&cat=&name=MyComputer.zip&proddesc=Icons&catdesc=Computer/OS&namedesc=MyComputer", 300000, r'(?:href|src)="([^"]*(?:download|dl\.php|\.zip|filesubmit)[^"]*)"')
show("mediafire capture", f"{WB}/web/2010/http://www.mediafire.com/?bwhz2iumxb41f8u", 300000, r'https?://download\d*\.mediafire\.com/[^"\'<> ]+')
cdx("url=filesubmit.com/*&output=txt&fl=timestamp,original,statuscode,mimetype,length&limit=15&filter=statuscode:200", "filesubmit 200s")
cdx("url=filesubmit.com/dl.php*&output=txt&fl=timestamp,original,statuscode,mimetype&limit=15", "filesubmit dl.php any")
cdx("url=themexp.org/*&output=txt&fl=timestamp,original,statuscode,mimetype,length&filter=mimetype:application/.*&limit=15", "themexp.org files")
cdx("url=themexp.org/*&output=txt&fl=original&filter=mimetype:application/.*&collapse=urlkey&limit=100000", "themexp.org file count")
cdx("url=desktopthemes.co/wp-content/uploads/*&output=txt&fl=original,statuscode,mimetype&filter=!mimetype:image/.*&collapse=urlkey&limit=20", "desktopthemes non-image uploads")
cdx("url=download*.mediafire.com&matchType=domain&output=txt&fl=original&limit=5", "mediafire direct")

os.makedirs("reports", exist_ok=True)
open("reports/probe.txt", "w").write("\n".join(out) + "\n")
if os.environ.get("PUSH"):
    os.system(f"git add reports/probe.txt && git commit -qm 'probe report' && git push -q origin HEAD:{os.environ['PUSH']}")
