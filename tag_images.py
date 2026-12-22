#!/usr/bin/env python3
"""
Tag gallery images using GPT-4o-mini vision analysis + programmatic color extraction.

Reads metadata.json from gh-pages, sends untagged thumbnails to the OpenAI
API, extracts color palettes via Pillow, and writes structured tags back.

Progress is cached in tags_progress.json so runs can be resumed.

Usage:
  export OPENAI_API_KEY=sk-...
  python3 tag_images.py           # writes metadata locally
  python3 tag_images.py --push    # also pushes updated gh-pages

Env vars:
  OPENAI_API_KEY       - required
  GITHUB_TOKEN         - required only with --push (CI)
  GITHUB_REPOSITORY    - set automatically by GitHub Actions
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from gallery_common import SUBJECT_VOCAB, normalize_tag_values, ssl_context, thumb_url

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROGRESS_FILE = os.path.join(SCRIPT_DIR, "tags_progress.json")
THUMB_CACHE = "/tmp/wallbing-thumbs"

OPENAI_URL = "https://api.openai.com/v1/chat/completions"
MODEL = "gpt-4o-mini"
MAX_WORKERS = 10
SAVE_EVERY = 50

SYSTEM_PROMPT = f"""\
You are an image tagger for a wallpaper gallery. Analyze the provided image \
and return a JSON object with exactly these fields:

- "subject": array of 1-3 tags from this vocabulary: {json.dumps(SUBJECT_VOCAB)}
  If the image clearly shows exactly two animals, include "two_animals" in \
subject (in addition to "animal" or "bird" as appropriate).
- "season": one of "spring", "summer", "autumn", "winter", or null if unclear
- "country": country name string if identifiable, or null. Use the title and \
background description for clues the image alone may not reveal.
- "region": broader geographic region (e.g. "Southeast Asia", "Scandinavia", \
"Pacific Northwest"), or null
- "time_of_day": one of "dawn", "day", "dusk", "night"
- "mood": one of "serene", "dramatic", "vibrant", "cozy", "mystical", "stark"
- "ai_description": 4-5 sentences describing what you see. Be specific: name \
species, landmarks, geological formations, architectural styles, weather \
phenomena. Mention spatial layout (foreground, background), distinctive \
textures or patterns, and any text or signs visible.
- "keywords": array of 10-20 specific, searchable terms. Include:
  * Specific species and common names (both scientific-sounding and colloquial)
  * Landmark and place names
  * Quantities and groupings ("two", "pair", "flock", "solo")
  * Materials and textures ("cobblestone", "stained glass", "terraced")
  * Activities and states ("flying", "hunting", "blooming", "frozen")
  * Broader category synonyms a user might search for
  * If the image shows an animal, always include the word "animal"
  * If it shows a building, always include "architecture" or "building"
- "search_text": 50-100 words optimized for keyword search. Include synonyms, \
alternate names, related concepts, and terms a user might type into a search box. \
Prioritize breadth of vocabulary over prose quality.

Return ONLY valid JSON, no markdown fences."""


TRANSLATE_BATCH = 25
TRANSLATE_PROMPT = """\
You translate photo titles for a wallpaper gallery into natural English. \
Use the usual English names for places and species. Return every title with its \
number. If a title is already in English, return it unchanged."""
TRANSLATE_SCHEMA = {
    "type": "object",
    "properties": {
        "titles": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"number": {"type": "integer"}, "english": {"type": "string"}},
                "required": ["number", "english"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["titles"],
    "additionalProperties": False,
}

SSL_CTX = ssl_context()


# ── Data helpers ──────────────────────────────────────────────────────────


def load_metadata_from_ghpages():
    subprocess.run(
        ["git", "fetch", "origin", "gh-pages"],
        capture_output=True, text=True, cwd=SCRIPT_DIR,
    )
    for ref in ("origin/gh-pages", "gh-pages"):
        result = subprocess.run(
            ["git", "show", f"{ref}:metadata.json"],
            capture_output=True, text=True, cwd=SCRIPT_DIR,
        )
        if result.returncode == 0:
            return json.loads(result.stdout)
    print("ERROR: could not read metadata.json from gh-pages", file=sys.stderr)
    sys.exit(1)


def load_progress(progress_file=PROGRESS_FILE):
    if progress_file and os.path.isfile(progress_file):
        with open(progress_file) as f:
            return json.load(f)
    return {}


def save_progress(progress, progress_file=PROGRESS_FILE):
    if progress_file:
        with open(progress_file, "w") as f:
            json.dump(progress, f, indent=2)


def download_thumbnail(bing_url, slug):
    os.makedirs(THUMB_CACHE, exist_ok=True)
    path = os.path.join(THUMB_CACHE, f"{slug}.jpg")
    if os.path.isfile(path) and os.path.getsize(path) > 1024:
        with open(path, "rb") as f:
            return f.read()
    url = thumb_url(bing_url)
    req = urllib.request.Request(url, headers={"User-Agent": "wallbing-tag/1.0"})
    try:
        data = urllib.request.urlopen(req, timeout=15, context=SSL_CTX).read()
        if len(data) > 1024:
            with open(path, "wb") as f:
                f.write(data)
            return data
    except Exception:
        pass
    return None


# ── OpenAI API ────────────────────────────────────────────────────────────


def call_openai(api_key, image_url, title, api_description=None):
    user_content = [
        {
            "type": "image_url",
            "image_url": {"url": image_url, "detail": "low"},
        },
        {
            "type": "text",
            "text": f"Title: {title}",
        },
    ]
    if api_description:
        user_content.append({
            "type": "text",
            "text": f"Background description: {api_description}",
        })

    return post_chat(api_key, {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        "response_format": {"type": "json_object"},
        "max_tokens": 800,
        "temperature": 0.3,
    })


def post_chat(api_key, body):
    """Send a chat request and return the parsed JSON reply."""
    req = urllib.request.Request(
        OPENAI_URL,
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )

    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60, context=SSL_CTX) as r:
                resp = json.loads(r.read())
            content = resp["choices"][0]["message"]["content"]
            return json.loads(content)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait = 2 ** (attempt + 1)
                print(f"    Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            raise
        except (json.JSONDecodeError, KeyError, IndexError):
            if attempt < 2:
                time.sleep(1)
                continue
            raise
    return None


def validate_tags(raw):
    """Ensure the response has the expected shape; return cleaned dict or None."""
    if not isinstance(raw, dict):
        return None
    tags = {}
    subj = raw.get("subject", [])
    tags["subject"] = [s for s in subj if s in SUBJECT_VOCAB][:3] if isinstance(subj, list) else []

    for field in ("season", "country", "region", "time_of_day", "mood", "ai_description", "search_text"):
        val = raw.get(field)
        tags[field] = val if isinstance(val, str) else None
    normalize_tag_values(tags)

    kw = raw.get("keywords", [])
    tags["keywords"] = [str(k) for k in kw][:20] if isinstance(kw, list) else []

    return tags


# ── gh-pages push ─────────────────────────────────────────────────────────


def push_to_ghpages(metadata):
    """Checkout gh-pages worktree, write metadata + rebuild HTML, commit, push."""
    deploy = "/tmp/gh-pages-tag-deploy"

    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not token or not repo:
        print("GITHUB_TOKEN / GITHUB_REPOSITORY not set, skipping push")
        return

    url = f"https://x-access-token:{token}@github.com/{repo}.git"
    os.makedirs(deploy, exist_ok=True)
    subprocess.run(
        ["git", "clone", "--depth", "1", "--branch", "gh-pages", url, deploy],
        check=True, capture_output=True, text=True,
    )

    with open(os.path.join(deploy, "metadata.json"), "w") as f:
        json.dump(metadata, f, indent=2)

    sys.path.insert(0, SCRIPT_DIR)
    import build_gallery
    old_deploy = build_gallery.DEPLOY_DIR
    build_gallery.DEPLOY_DIR = deploy
    build_gallery.build_index(metadata)
    build_gallery.build_search_index(metadata)
    build_gallery.build_browse_index(metadata)
    build_gallery.DEPLOY_DIR = old_deploy

    git = lambda *a: subprocess.run(
        ["git", "-C", deploy] + list(a), check=True, capture_output=True, text=True,
    )
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    git("add", "-A")
    diff = subprocess.run(
        ["git", "-C", deploy, "diff", "--cached", "--stat"],
        capture_output=True, text=True,
    )
    if diff.stdout.strip():
        tagged = sum(1 for e in metadata.values() if "tags" in e)
        git("commit", "-m", f"Tag images: {tagged}/{len(metadata)} tagged")
        git("push", "origin", "gh-pages", "--force")
        print("Pushed to gh-pages")
    else:
        print("No changes to push")


def translate_titles(metadata, api_key):
    """Translate regional titles into English in place; title_local keeps the original.

    Titles that fail or are missing from the reply are retried on the next run.
    """
    todo = [e for e in metadata.values()
            if e.get("title_local") == e["title"] and not e.get("title_checked")]
    if not todo:
        return
    batches = [todo[i:i + TRANSLATE_BATCH] for i in range(0, len(todo), TRANSLATE_BATCH)]

    def _translate(batch):
        reply = post_chat(api_key, {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": TRANSLATE_PROMPT},
                {"role": "user", "content": "\n".join(f"{n}. {e['title_local']}" for n, e in enumerate(batch))},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "titles", "strict": True, "schema": TRANSLATE_SCHEMA},
            },
            "temperature": 0,
        })
        return {t["number"]: t["english"].strip() for t in reply["titles"]}

    checked = changed = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(_translate, batch): batch for batch in batches}
        for fut in as_completed(futures):
            try:
                english = fut.result()
            except Exception as exc:
                print(f"  ERROR translating titles: {exc}")
                continue
            for n, entry in enumerate(futures[fut]):
                if english.get(n):
                    entry["title"] = english[n]
                    entry["title_checked"] = True  # some titles are the same in English
                    checked += 1
                    changed += entry["title"] != entry["title_local"]
    print(f"Translated titles: {checked}/{len(todo)} checked, {changed} changed")


def tag_untagged_entries(metadata, api_key, progress_file=PROGRESS_FILE):
    """Tag all untagged entries in metadata in-place (parallel thumbnail + color + OpenAI).

    Returns (completed, failed).
    """
    progress = load_progress(progress_file)
    if progress:
        print(f"  {len(progress)} entries already tagged in progress cache")
        for slug, tags in progress.items():
            if slug in metadata and "tags" not in metadata[slug]:
                metadata[slug]["tags"] = tags

    to_tag = [(slug, entry) for slug, entry in metadata.items() if "tags" not in entry]
    print(f"  {len(to_tag)} entries need tagging")
    if not to_tag:
        return 0, 0

    from color_extract import extract_palette

    completed = 0
    failed = 0

    def _tag_one(slug_entry):
        slug, entry = slug_entry
        thumb_data = download_thumbnail(entry["bing_url"], slug)
        if not thumb_data:
            # Tagged entries are never revisited, so leave it untagged to retry next run.
            raise RuntimeError("thumbnail unavailable")
        palette = extract_palette(thumb_data)
        thumb = thumb_url(entry["bing_url"])
        title = entry.get("title") or slug
        api_desc = entry.get("description")
        raw_tags = call_openai(api_key, thumb, title, api_desc)
        return slug, raw_tags, palette

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(_tag_one, item): item for item in to_tag}
        for fut in as_completed(futures):
            slug, entry = futures[fut]
            try:
                _s, raw_tags, palette = fut.result()
                tags = validate_tags(raw_tags)
                if tags:
                    tags["color_palette"] = palette
                    metadata[slug]["tags"] = tags
                    progress[slug] = tags
                    completed += 1
                else:
                    failed += 1
                    print(f"  INVALID response for {slug}")
            except Exception as exc:
                failed += 1
                print(f"  ERROR tagging {slug}: {exc}")

            total_done = completed + failed
            if total_done % SAVE_EVERY == 0:
                save_progress(progress, progress_file)
                print(f"  Progress: {total_done}/{len(to_tag)} "
                      f"({completed} ok, {failed} failed)")

    save_progress(progress, progress_file)
    tagged_total = sum(1 for e in metadata.values() if "tags" in e)
    print(f"Done tagging: {completed} newly tagged, {failed} failed ({tagged_total}/{len(metadata)} total)")
    return completed, failed


# ── Main ──────────────────────────────────────────────────────────────────


def main():
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        print("OPENAI_API_KEY not set, skipping tagging")
        return

    do_push = "--push" in sys.argv

    print("Loading metadata from gh-pages...")
    metadata = load_metadata_from_ghpages()
    print(f"  {len(metadata)} entries")

    completed, _failed = tag_untagged_entries(metadata, api_key)
    if completed == 0 and not do_push:
        print("Nothing to do.")
        return

    if do_push:
        push_to_ghpages(metadata)
    else:
        out = os.path.join(SCRIPT_DIR, "metadata_tagged.json")
        with open(out, "w") as f:
            json.dump(metadata, f, indent=2)
        print(f"Wrote {out}")


if __name__ == "__main__":
    main()
