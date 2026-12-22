#!/usr/bin/env python3
"""
Build and deploy a CDN-backed Bing image-of-the-day gallery to GitHub Pages.

All images (thumbnails + full-res) are served from Bing CDN. Nothing is hosted.
Historical data lives in metadata.json on gh-pages; each run only adds new
entries from the Bing API.

Expected env vars:
  GITHUB_TOKEN          - GitHub token for pushing to gh-pages
  GITHUB_REPOSITORY     - owner/repo (set automatically by GitHub Actions)
  OPENAI_API_KEY        - optional; if set, tags untagged images before building

Pass --backfill once to import older and regional photos (see backfill.py).
"""
from collections import defaultdict
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta

from color_extract import COLOR_BUCKETS
from gallery_common import COUNTRY_TO_CONTINENT, normalize_tag_values

BING_API_URL = "https://www.bing.com/HPImageArchive.aspx?format=js&idx=0&n=8&mkt="
# English first, so a photo shown in several places gets an English title.
BING_MARKETS = ("en-US", "en-GB", "en-CA", "en-IN", "ROW", "de-DE", "fr-FR", "it-IT",
                "es-ES", "pt-BR", "fr-CA", "ja-JP", "zh-CN")
BING_BASE = "https://www.bing.com"
RES_RE = re.compile(r"_\d+x\d+\.jpg", re.IGNORECASE)
LOCALE_RE = re.compile(r"_[A-Z]{2}-[A-Z]{2}\d+|_ROW\d+")
DEPLOY_DIR = "/tmp/gh-pages-deploy"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(SCRIPT_DIR, "static")
STATIC_FILES = ("index.html", "style.css", "app.js")


def repo_url():
    token = os.environ["GITHUB_TOKEN"]
    repo = os.environ["GITHUB_REPOSITORY"]
    return f"https://x-access-token:{token}@github.com/{repo}.git"


def fetch_json(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "wallbing-gallery/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def slug_from_bing_url(bing_url):
    if "OHR." not in bing_url:
        return None
    raw = bing_url.split("OHR.", 1)[-1]
    raw = re.split(r"\.(jpg|png)", raw, flags=re.IGNORECASE)[0]
    if not LOCALE_RE.search(raw):
        return None
    return raw


def base_name(slug):
    """Strip the locale+ID suffix to get the image name, e.g. 'MayotteCoral'."""
    return LOCALE_RE.split(slug)[0]


def regions_of(entry):
    """Entries from before regions were recorded all came from the US feed."""
    return entry.get("regions") or ["US"]


def local_day(fullstartdate):
    """Local date for a UTC start time like '202612211500'.

    Regions east of UTC start their day late on the previous UTC date.
    """
    start = datetime.strptime(fullstartdate, "%Y%m%d%H%M")
    return str((start + timedelta(hours=12)).date())


def title_from_copyright(text):
    return re.split(r"\s*[(（]\s*©", text)[0].strip(" :：")


# ── Clone or init gh-pages ────────────────────────────────────────────────

def clone_gh_pages():
    url = repo_url()
    os.makedirs(DEPLOY_DIR, exist_ok=True)
    result = subprocess.run(
        ["git", "clone", "--depth", "1", "--branch", "gh-pages", url, DEPLOY_DIR],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        # Starting fresh ends in a force-push, so only do it when the branch is
        # confirmed missing (exit code 2), never on a network or auth failure.
        probe = subprocess.run(
            ["git", "ls-remote", "--exit-code", "--heads", url, "gh-pages"],
            capture_output=True, text=True,
        )
        if probe.returncode != 2:
            sys.exit("ERROR: could not clone gh-pages; stopping so the existing gallery is not overwritten")
        print("gh-pages branch not found, will create orphan")
        subprocess.run(["git", "init", DEPLOY_DIR], check=True, capture_output=True)
        subprocess.run(
            ["git", "-C", DEPLOY_DIR, "remote", "add", "origin", url],
            check=True, capture_output=True,
        )
        subprocess.run(
            ["git", "-C", DEPLOY_DIR, "checkout", "--orphan", "gh-pages"],
            check=True, capture_output=True,
        )


# ── Load / save metadata ─────────────────────────────────────────────────

def load_metadata():
    path = os.path.join(DEPLOY_DIR, "metadata.json")
    if os.path.isfile(path):
        with open(path) as f:
            entries = json.load(f)
        print(f"Loaded {len(entries)} existing entries from metadata.json")
        return entries
    print("No existing metadata.json, starting fresh")
    return {}


def purge_invalid(entries):
    """Remove entries whose slug lacks a valid locale pattern."""
    invalid = [s for s in entries if not LOCALE_RE.search(s)]
    for s in invalid:
        del entries[s]
    if invalid:
        print(f"  Purged {len(invalid)} entries with invalid slugs")


def normalize_tags(entries):
    for entry in entries.values():
        if entry.get("tags"):
            normalize_tag_values(entry["tags"])


def save_metadata(entries):
    path = os.path.join(DEPLOY_DIR, "metadata.json")
    with open(path, "w") as f:
        json.dump(entries, f, indent=2)
    print(f"Wrote metadata.json ({len(entries)} entries)")


# ── Data sources ──────────────────────────────────────────────────────────

def index_by_name(entries):
    names = defaultdict(list)
    for slug in entries:
        names[base_name(slug)].append(slug)
    return names


def add_photo(entries, names, market, day, title, url):
    """Add one day's photo, or note the region if the gallery already has that photo.

    A title that is not in English is also kept in title_local; tagging then
    replaces title with a translation.
    """
    slug = slug_from_bing_url(url)
    region = market.split("-")[-1]
    is_us = region == "US"
    english = market.startswith("en-") or market == "ROW"

    entry = entries.get(slug)
    if not entry:
        # Bing gives each region its own ID for the same photo, but the name is shared.
        same = [entries[s] for s in names[base_name(slug)]]
        if is_us:
            same = [e for e in same if "US" not in regions_of(e)]
        if same:
            entry = max(same, key=lambda e: e["date"])
        else:
            entry = entries[slug] = {"date": day, "title": title, "bing_url": url, "regions": [region]}
            if not english:
                entry["title_local"] = title
            names[base_name(slug)].append(slug)

    if is_us:
        entry["date"] = day
    if english and (is_us or entry["title"] == entry.get("title_local")):
        entry["title"] = title
    entry["regions"] = sorted({region, *regions_of(entry)})


def merge_bing_api(entries):
    names = index_by_name(entries)
    for market in BING_MARKETS:
        # Bing has no feed called ROW; it sends its "rest of world" photos to Australia.
        feed = "en-AU" if market == "ROW" else market
        try:
            data = fetch_json(BING_API_URL + feed, timeout=30)
        except Exception as exc:
            print(f"Warning: Bing API fetch failed for {market} ({exc}), continuing without it")
            continue
        count = 0
        for img in data.get("images", []):
            uhd_url = BING_BASE + RES_RE.sub("_UHD.jpg", img.get("url", ""))
            uhd_url = uhd_url.split(".jpg")[0] + ".jpg"  # strip trailing query params
            if not slug_from_bing_url(uhd_url) or not img.get("fullstartdate"):
                continue
            day = local_day(img["fullstartdate"])
            add_photo(entries, names, market, day, title_from_copyright(img.get("copyright", "")), uhd_url)
            count += 1
        print(f"  Merged {count} entries from Bing API ({market})")


def dedup(entries):
    """Remove duplicate entries that share the same date and base image name.

    Bing occasionally re-publishes the same photo with a different CDN ID.
    Keep the entry whose slug comes first alphabetically (stable, deterministic).
    """
    groups = defaultdict(list)
    for slug, entry in entries.items():
        key = (entry.get("date", ""), base_name(slug))
        groups[key].append(slug)

    removed = 0
    for (_date, _bname), slugs in groups.items():
        if len(slugs) <= 1:
            continue
        slugs.sort()
        kept = entries[slugs[0]]
        kept["regions"] = sorted({r for s in slugs for r in regions_of(entries[s])})
        for dup in slugs[1:]:
            del entries[dup]
            removed += 1
    if removed:
        print(f"  Removed {removed} duplicate entries")


# ── Static site & JSON index generation ───────────────────────────────────

def _sorted_slugs(entries):
    return sorted(
        entries.keys(), key=lambda k: (entries[k]["date"], k), reverse=True
    )


def build_index(entries):
    """Copy static frontend assets (index.html, style.css, app.js) to DEPLOY_DIR."""
    os.makedirs(DEPLOY_DIR, exist_ok=True)
    for fname in STATIC_FILES:
        src = os.path.join(STATIC_DIR, fname)
        dst = os.path.join(DEPLOY_DIR, fname)
        shutil.copy2(src, dst)
    print(f"Copied static assets ({', '.join(STATIC_FILES)}) for {len(entries)} entries")


def build_search_index(entries):
    """Build catalog.json (lightweight UI metadata) and search.json (full-text search strings)."""
    sorted_slugs = _sorted_slugs(entries)
    catalog = []
    search_texts = []
    for slug in sorted_slugs:
        entry = entries[slug]
        tags = entry.get("tags", {})
        parts = [
            entry.get("title") or slug,
            entry.get("title_local") or "",
            " ".join(tags.get("subject", [])),
            tags.get("country") or "",
            tags.get("mood") or "",
            tags.get("season") or "",
        ]
        if tags.get("keywords"):
            parts.append(" ".join(tags["keywords"]))
        if tags.get("search_text"):
            parts.append(tags["search_text"])
        if not tags.get("search_text") and tags.get("ai_description"):
            parts.append(tags["ai_description"])
        q = " ".join(p for p in parts if p).lower()
        search_texts.append(q)

        rec = {
            "s": slug,
            "t": entry.get("title") or slug,
            "d": entry.get("date", ""),
            "u": entry["bing_url"],
        }
        if entry.get("title_local"):
            rec["tl"] = entry["title_local"]
        if "US" not in regions_of(entry):
            rec["r"] = regions_of(entry)
        if tags.get("country"):
            rec["co"] = tags["country"]
        if tags.get("subject"):
            rec["sub"] = tags["subject"]
        if tags.get("season"):
            rec["sea"] = tags["season"]
        if tags.get("mood"):
            rec["mood"] = tags["mood"]
        tod = tags.get("time_of_day")
        if tod and tod != "null":
            rec["tod"] = tod
        if tags.get("color_palette"):
            rec["cp"] = tags["color_palette"]
        catalog.append(rec)

    catalog_path = os.path.join(DEPLOY_DIR, "catalog.json")
    with open(catalog_path, "w") as f:
        json.dump(catalog, f, separators=(",", ":"))
    cat_kb = os.path.getsize(catalog_path) / 1024
    print(f"Wrote catalog.json ({len(catalog)} entries, {cat_kb:.0f} KB)")

    search_path = os.path.join(DEPLOY_DIR, "search.json")
    with open(search_path, "w") as f:
        json.dump(search_texts, f, separators=(",", ":"))
    search_kb = os.path.getsize(search_path) / 1024
    print(f"Wrote search.json ({len(search_texts)} entries, {search_kb:.0f} KB)")


def build_browse_index(entries):
    """Build browse.json: category -> list of integer indices (matching search.json order) and counts."""
    sorted_slugs = _sorted_slugs(entries)
    by_subject = defaultdict(list)
    by_season = defaultdict(list)
    by_mood = defaultdict(list)
    by_country = defaultdict(list)
    by_tod = defaultdict(list)
    by_market = defaultdict(list)
    country_to_region = {}

    css_name_to_bucket = {}
    for label, _hex, css_names in COLOR_BUCKETS:
        for name in css_names:
            css_name_to_bucket[name] = label
    by_color_bucket = defaultdict(set)

    for idx, slug in enumerate(sorted_slugs):
        entry = entries[slug]
        tags = entry.get("tags", {})
        for region in regions_of(entry):
            by_market[region].append(idx)
        for s in tags.get("subject", []):
            by_subject[s].append(idx)
        sea = tags.get("season")
        if sea:
            by_season[sea].append(idx)
        mood = tags.get("mood")
        if mood:
            by_mood[mood].append(idx)
        co = tags.get("country")
        if co:
            by_country[co].append(idx)
            country_to_region[co] = COUNTRY_TO_CONTINENT.get(co, "Other")
        tod = tags.get("time_of_day")
        if tod and tod != "null":
            by_tod[tod].append(idx)
        for c in tags.get("color_palette", []):
            cname = c.get("name")
            if cname:
                bucket = css_name_to_bucket.get(cname)
                if bucket:
                    by_color_bucket[bucket].add(idx)

    # Derive "two_animals" from existing tags: animal/bird + "two"/"pair" in keywords or search text
    two_animals_set = set(by_subject.get("two_animals", []))
    quantity_terms = ("two", "pair")
    for idx, slug in enumerate(sorted_slugs):
        if idx in two_animals_set:
            continue
        entry = entries[slug]
        tags = entry.get("tags", {})
        subs = tags.get("subject", [])
        if "animal" not in subs and "bird" not in subs:
            continue
        parts = [
            entry.get("title") or slug,
            " ".join(tags.get("subject", [])),
            tags.get("country") or "",
            tags.get("mood") or "",
            tags.get("season") or "",
        ]
        if tags.get("keywords"):
            parts.append(" ".join(tags["keywords"]))
        if tags.get("search_text"):
            parts.append(tags["search_text"])
        if not tags.get("search_text") and tags.get("ai_description"):
            parts.append(tags.get("ai_description") or "")
        searchable = " ".join(p for p in parts if p).lower()
        if any(re.search(r"\b" + re.escape(term) + r"\b", searchable) for term in quantity_terms):
            two_animals_set.add(idx)
    by_subject["two_animals"] = sorted(two_animals_set)

    browse = {
        "subject": dict(by_subject),
        "subject_counts": {s: len(idxs) for s, idxs in by_subject.items()},
    }
    browse["market"] = dict(by_market)
    browse["market_counts"] = {k: len(v) for k, v in by_market.items()}
    if by_season:
        browse["season"] = dict(by_season)
        browse["season_counts"] = {k: len(v) for k, v in by_season.items()}
    if by_mood:
        browse["mood"] = dict(by_mood)
        browse["mood_counts"] = {k: len(v) for k, v in by_mood.items()}
    if by_country:
        browse["country"] = dict(by_country)
        browse["country_counts"] = {k: len(v) for k, v in by_country.items()}
        browse["country_to_region"] = country_to_region
    if by_tod:
        browse["tod"] = dict(by_tod)
        browse["tod_counts"] = {k: len(v) for k, v in by_tod.items()}
    if by_color_bucket:
        browse["color_bucket"] = {
            label: sorted(by_color_bucket[label])
            for label, _hex, _names in COLOR_BUCKETS
            if label in by_color_bucket
        }
        browse["color_bucket_hex"] = {label: h for label, h, _names in COLOR_BUCKETS}
        browse["color_bucket_order"] = [label for label, _h, _n in COLOR_BUCKETS]
    path = os.path.join(DEPLOY_DIR, "browse.json")
    with open(path, "w") as f:
        json.dump(browse, f, separators=(",", ":"))
    size_kb = os.path.getsize(path) / 1024
    print(f"Wrote browse.json ({size_kb:.0f} KB)")


# ── Git commit + push ─────────────────────────────────────────────────────

def commit_and_push(entries):
    git = lambda *args: subprocess.run(
        ["git", "-C", DEPLOY_DIR] + list(args),
        check=True, capture_output=True, text=True,
    )
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    git("add", "-A")

    diff = subprocess.run(
        ["git", "-C", DEPLOY_DIR, "diff", "--cached", "--stat"],
        capture_output=True, text=True,
    )
    if diff.stdout.strip():
        git("commit", "-m", f"Update gallery: {len(entries)} images")
        git("push", "origin", "gh-pages", "--force")
        print("Pushed to gh-pages")
    else:
        print("No changes to commit")


# ── Main ──────────────────────────────────────────────────────────────────

def main():
    clone_gh_pages()
    entries = load_metadata()
    purge_invalid(entries)
    if "--backfill" in sys.argv:
        import backfill
        backfill.run(entries)
    merge_bing_api(entries)
    dedup(entries)
    print(f"Total gallery entries: {len(entries)}")

    api_key = os.environ.get("OPENAI_API_KEY", "")
    if api_key and "--no-tag" not in sys.argv:
        import tag_images
        tag_images.translate_titles(entries, api_key)
        tag_images.tag_untagged_entries(entries, api_key)

    normalize_tags(entries)
    save_metadata(entries)
    build_index(entries)
    build_search_index(entries)
    build_browse_index(entries)
    commit_and_push(entries)


if __name__ == "__main__":
    main()
