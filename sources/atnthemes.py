"""Legacy complete themes (type=theme) still listed on addons.thunderbird.net (Thunderbird/SeaMonkey)."""
import json, re, time, urllib.request
from lib import UA

API = "https://addons.thunderbird.net/api/v4/addons/search/?type=theme&page_size=50&lang=en-US&page="
NAMES = {"thunderbird": "Thunderbird", "seamonkey": "SeaMonkey", "firefox": "Firefox"}


def fetch(url):
    time.sleep(1)
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60))


def loc(v):
    return (v.get("en-US") or next(iter(v.values()), "")) if isinstance(v, dict) else (v or "")


def item(r):
    cv, comp = r["current_version"], r["current_version"]["compatibility"]
    app = next((NAMES[k] for k in ("thunderbird", "seamonkey", "firefox") if k in comp), "Thunderbird")
    files = cv.get("files") or []
    prev = (r.get("previews") or [{}])[0].get("image_url") or r.get("icon_url")
    vers = ", ".join(f"{NAMES.get(k, k)} {v['min']}-{v['max']}" for k, v in comp.items())
    return dict(app=app, id=f"atntheme-{r['id']}", title=loc(r["name"]).strip(),
                date=(files[0]["created"] if files else r["last_updated"])[:10],
                tags=["Skins & Themes"] + ([f"{NAMES.get(k, k)} {v['min']}-{v['max']}" for k, v in comp.items()]),
                page=r["url"], preview=prev, download=files[0]["url"].split("?")[0] if files else None,
                extra={"Author": ", ".join(a["name"] for a in r["authors"]), "Versions": vers,
                       "Version": cv["version"], "GUID": r["guid"]})


def scrape():
    out, p = [], 1
    while True:
        d = fetch(API + str(p))
        out += [item(r) for r in d["results"]]
        if not d["next"]:
            return out
        p += 1


if __name__ == "__main__":
    items = scrape()
    json.dump(items, open("candidates/atnthemes.json", "w"), indent=1, ensure_ascii=False)
    print(len(items))
