"""
One-time import of older and regional photos, run with `build_gallery.py --backfill`.

Bing only lists the last 8 days, but it still serves the photos themselves back to
June 2018. Public archives recorded each day's image ID, so this looks the IDs up
there and keeps the ones Bing still serves. It also corrects the dates of existing
US photos, many of which were recorded one day late before 2024.
"""
from concurrent.futures import ThreadPoolExecutor
import re
import urllib.error
import urllib.request

from build_gallery import (
    BING_BASE, add_photo, base_name, fetch_json, index_by_name, local_day, title_from_copyright,
)

FIRST_DATE = "2018-06-01"
ZIGOU = "https://raw.githubusercontent.com/zigou23/Bing-Daily-Wallpaper/831752388b8dca1b7c42f7cecc11e6e9ec85b697/bing/"
NPANUHIN = "https://raw.githubusercontent.com/npanuhin/Bing-Wallpaper-Archive/1faad79ac5d19cfe89567644a1425565253364c3/api/"
ZHU = "https://raw.githubusercontent.com/Zhu-junwei/bing-wallpaper-archive/55f89aa6770e300f0c702a01b1307b1b173727d9/"

# English first, so a photo shown in several places gets an English title.
MARKETS = ("en-US", "en-GB", "en-CA", "en-IN", "ROW", "de-DE", "fr-FR", "it-IT",
           "es-ES", "pt-BR", "fr-CA", "ja-JP", "zh-CN")
ID_RE = re.compile(r"id=(OHR\.[A-Za-z0-9]+_(?:[A-Z]{2}-[A-Z]{2}|ROW)\d+)")


def iso_date(day):
    return day if "-" in day else f"{day[:4]}-{day[4:6]}-{day[6:8]}"


def collect():
    """Return [(market, date, title, image id)], listing each image ID once."""
    rows, seen = [], set()

    def add(market, day, title, url):
        m = ID_RE.search(url or "")
        if m and title and day >= FIRST_DATE and m.group(1) not in seen:
            seen.add(m.group(1))
            rows.append((market, day, title, m.group(1)))

    for market in MARKETS:
        lang, _, country = market.partition("-")
        npanuhin = fetch_json(f"{NPANUHIN}{country or 'ROW'}/{lang if country else 'en'}.json")
        # Its early titles describe the photo better, but have no image ID, so they are matched by date.
        titles = {x["date"]: x["title"] for x in npanuhin if not x.get("bing_url")}
        # zigou23 has the most reliable dates, so it goes first.
        for folder in ("old-2408/", ""):
            for x in fetch_json(f"{ZIGOU}{folder}bing_{market}.json"):
                day = local_day(x["fullstartdate"]) if x.get("fullstartdate") else iso_date(x["date"])
                title = titles.get(day) or title_from_copyright(x["copyright"])
                add(market, day, title, x.get("url") or x["urlbase"])
        for x in npanuhin:
            add(market, x["date"], x["title"], x.get("bing_url"))
        if market == "zh-CN":
            for x in fetch_json(f"{ZHU}Bing_zh-CN_all.json")["images"]:
                add(market, iso_date(x["enddate"]), title_from_copyright(x["copyright"]), x["urlbase"])
    return rows


def live_url(image_id):
    """Best URL Bing still serves for this image, or None."""
    for size in ("UHD", "1920x1080"):
        url = f"{BING_BASE}/th?id={image_id}_{size}.jpg"
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "wallbing-gallery/1.0"})
                with urllib.request.urlopen(req, timeout=30):
                    return url
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    break
            except OSError:
                pass
    return None


def run(entries):
    rows = collect()
    print(f"Backfill: {len(rows)} photos listed in the archives")

    by_id = {ID_RE.search(e["bing_url"]).group(1): e for e in entries.values() if ID_RE.search(e["bing_url"])}
    fixed, pending = 0, []
    for market, day, title, image_id in rows:
        entry = by_id.get(image_id)
        if not entry:
            pending.append((market, day, title, image_id))
            continue
        if market.startswith("en-"):
            entry["title"] = title
        if entry["date"] != day:
            entry["date"] = day
            fixed += 1
    print(f"  Corrected {fixed} dates")

    # A regional copy of a photo that is already listed only adds a region, so skip checking those.
    names = index_by_name(entries)
    listed = {name for name, slugs in names.items() if slugs}
    listed |= {base_name(i[4:]) for m, _d, _t, i in pending if m == "en-US"}
    to_check = [i for m, _d, _t, i in pending if m == "en-US" or base_name(i[4:]) not in listed]
    with ThreadPoolExecutor(max_workers=12) as pool:
        live = dict(zip(to_check, pool.map(live_url, to_check)))
    before = len(entries)
    for market, day, title, image_id in pending:
        url = live.get(image_id)
        if image_id not in live and names[base_name(image_id[4:])]:
            url = f"{BING_BASE}/th?id={image_id}_UHD.jpg"
        if url:
            add_photo(entries, names, market, day, title, url)
    print(f"  Added {len(entries) - before} photos; {sum(u is None for u in live.values())} listed images are no longer on Bing")
