import urllib.request, time, re, collections
UA = {"User-Agent": "customization-museum/0.1 (+https://github.com/melo-foundation/customization-museum)"}
def get(u):
    for i in range(4):
        try:
            return urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=120).read().decode("utf-8", "replace")
        except Exception as e:
            print("ERR", u, e); time.sleep(10)
    return ""
C = "https://web.archive.org/cdx/search/cdx?fl=timestamp,original,statuscode&collapse=urlkey&from=20180601&limit=50000"
for host in ["classicshell.net", "www.classicshell.net"]:
    for path in ["viewforum.php", "viewtopic.php", "download/file.php"]:
        t = get(f"{C}&url={host}/forum/{path}&matchType=prefix")
        lines = t.splitlines()
        print("=====", host, path, len(lines))
        if path == "viewforum.php":
            for l in lines:
                if re.search(r"f=(17|18|21)\b", l): print(l)
        elif path == "viewtopic.php":
            fs = collections.Counter(re.search(r"f=(\d+)", l).group(1) if re.search(r"f=(\d+)", l) else "-" for l in lines)
            print(fs.most_common(30))
            for l in lines:
                if re.search(r"f=(17|18|21)\b", l) and "200" in l.split()[-1:]: print(l)
        else:
            ids = sorted(int(m) for l in lines for m in re.findall(r"id=(\d+)", l))
            print("file ids", len(ids), ids[:5], ids[-40:])
        time.sleep(3)
