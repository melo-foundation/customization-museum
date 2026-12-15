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

# second pass: ThemeXP's own file server and DesktopThemes attachment pages
cdx("url=files.themexp.org/*&output=txt&fl=original,statuscode,mimetype,length&collapse=urlkey&limit=40", "files.themexp.org sample")
cdx("url=files.themexp.org/*&output=txt&fl=statuscode,mimetype&collapse=urlkey&limit=200000", "files.themexp.org all (status mimetype)")
cdx("url=themexp.org/dl.php*&output=txt&fl=original,statuscode&collapse=urlkey&limit=20", "themexp dl.php")
cdx("url=themexp.org/download.php*&output=txt&fl=timestamp,original,statuscode,mimetype&collapse=urlkey&limit=10", "themexp download.php")
cdx("url=filesubmit.com/dl.php?www.themexp.org*&output=txt&fl=timestamp,original,statuscode,mimetype&limit=20", "filesubmit themexp")
cdx("url=filesubmit.com/dl.php?www.themexp.org*&output=txt&fl=statuscode&collapse=urlkey&limit=100000", "filesubmit themexp count")
body = show("themexp theme_detail capture", f"{WB}/web/2007/http://www.themexp.org/theme_control.php?view=theme_detail&type=icon&name=MyComputer.zip&mid=100058&page=preview", 300000, r'(?:href|src|action)="([^"]*)"')
body = show("desktopthemes attachment page", f"{WB}/web/20140819090517id_/http://desktopthemes.co/mcc-vs-for-xp/mcc-vs", 300000, r'(?:href|src)="([^"]*(?:upload|download|\.zip|\.rar|deviantart|attachment)[^"]*)"')
body = show("desktopthemes item page", f"{WB}/web/2014/http://desktopthemes.co/mcc-vs-for-xp", 300000, r'(?:href)="([^"]*(?:upload|download|\.zip|\.rar|deviantart|attachment|mediafire|box)[^"]*)"')
os.makedirs("reports", exist_ok=True)
open("reports/probe.txt", "w").write("\n".join(out) + "\n")
if os.environ.get("PUSH"):
    os.system(f"git add reports/probe.txt && git commit -qm 'probe report' && git push -q origin HEAD:{os.environ['PUSH']}")
