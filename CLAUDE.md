# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Wallbing is a Python-driven CI/CD pipeline that builds a browsable, AI-tagged gallery of Bing's daily wallpapers, deployed as a static site to GitHub Pages. Images are served from Bing's CDN (not hosted in the repo).

**Live site**: https://wmfrov.github.io/wallbing/

## Tech Stack

- **Build/Backend**: Python 3.11, Pillow, OpenAI API (GPT-4o-mini vision via `urllib.request`)
- **Frontend**: Standalone vanilla HTML/CSS/JS in `static/` (`index.html`, `style.css`, `app.js`), lazy-rendered in batches of 48 via `IntersectionObserver`
- **Deployment**: GitHub Actions → `gh-pages` branch (static HTML/CSS/JS/JSON)
- **Testing**: Python `unittest` (`tests/test_wallbing.py`), run on PRs via `.github/workflows/ci.yml`
- **No bundler, no transpiler, no JS framework**

## Commands

```bash
# Setup
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Run tests
python3 -m unittest discover -s tests -v

# Build gallery (+ tag untagged images when OPENAI_API_KEY is set) and push to gh-pages
python3 build_gallery.py
python3 build_gallery.py --no-tag  # skip tagging even if OPENAI_API_KEY is set
python3 build_gallery.py --backfill  # also import older and regional photos (one-time)

# Standalone tagging (optional; normally runs inside build_gallery.py)
python3 tag_images.py              # local only
python3 tag_images.py --push       # also pushes to gh-pages

# One-time backfill for re-tagging all images
python3 enrich_tags.py --test 50   # test on 50
python3 enrich_tags.py --push      # all + push
```

## Architecture

### Data Flow

GitHub Actions runs daily at 08:17 UTC: `build_gallery.py` clones `gh-pages` → fetches each region's Bing feed (`BING_MARKETS`) → merges into `metadata.json` → tags any untagged entries via `tag_images.tag_untagged_entries()` (concurrent thumbnail download, Pillow color extraction, and GPT-4o-mini vision) → copies `static/` assets and generates `catalog.json`, `search.json`, and `browse.json` → pushes once to `gh-pages`.

### Key Files

| File | Role |
|---|---|
| `build_gallery.py` | Core build: fetches Bing API, merges metadata, runs tagging when `OPENAI_API_KEY` is set, copies `static/` assets, and generates JSON indexes |
| `backfill.py` | One-time import (`--backfill`, or the `backfill` input on the workflow): reads image IDs from public archives pinned to a commit, keeps the ones Bing still serves (June 2018 on), and corrects existing US dates. Delete after it has run |
| `static/index.html`, `static/style.css`, `static/app.js` | Standalone gallery frontend with lazy 48-card rendering, live counts, URL sync, sort, random wallpaper, and lightbox |
| `tag_images.py` | AI tagging via GPT-4o-mini vision + parallel color extraction (`tag_untagged_entries()`, resumable via `tags_progress.json`) |
| `color_extract.py` | Extracts 5 dominant colors via Pillow median-cut quantization; holds `CSS_COLORS` (138 colors) and `COLOR_BUCKETS` (16 buckets) |
| `gallery_common.py` | Shared constants and helpers (`THUMB_RE`, `thumb_url`, `SUBJECT_VOCAB`, `ssl_context`), plus tag cleanup (`normalize_tag_values`, `COUNTRY_ALIASES`) and `COUNTRY_TO_CONTINENT` for the location dropdown |
| `enrich_tags.py` | One-time batch re-tagging script with improved prompts |
| `tests/test_wallbing.py` | Unit tests for color coverage, helpers, dedup/purge, output index consistency, and tag validation |

### Generated Files (on gh-pages)

- `index.html`, `style.css`, `app.js` — Static frontend assets copied from `static/`
- `metadata.json` — Full image metadata with tags and color palettes
- `catalog.json` — Lightweight ordered catalog for instant initial render and lightbox metadata
- `search.json` — Compact array of full-text search strings (lazy-loaded in the background)
- `browse.json` — Category filter aggregation using integer indices matching `catalog.json` order

### Frontend

The gallery JS supports: multi-dimensional filtering (AND across dimensions, OR within) with collapsible filter panel, instant initial render from `catalog.json` + background-loaded full-text search from `search.json`, live filtered result counts, empty state with reset, Newest/Oldest/Shuffle sort, URL query sync, 16-cell color spectrum grid, color similarity search (Euclidean RGB distance), geo dropdown grouped by continent, and lightbox with clickable tags, palette swatches, UHD preloading, mobile swipe, and random wallpaper (`R`).

### Color System

16 color buckets (Red, Coral, Orange, Gold, Yellow, Lime, Green, Emerald, Teal, Cyan, Sky, Blue, Purple, Pink, Brown, Gray) defined in `COLOR_BUCKETS` in `color_extract.py`, covering all 138 CSS named colors in `CSS_COLORS`.

### Regions

Bing gives each region its own image ID for the same photo but shares the name, so `add_photo()` matches on `base_name()` and records every region that showed it in `regions` (no field means US only). US dates win over regional ones. Photos never shown in the US keep their regional ID as the slug. Non-English titles are stored in `title_local`, and `tag_images.translate_titles()` replaces `title` with an English translation. `title_checked` marks the ones already done, since some titles are the same in English.

### Tag Schema (per image in metadata.json)

`subject` (array, up to 3), `season`, `country`, `region`, `time_of_day`, `mood`, `ai_description`, `keywords` (10-20), `search_text`, `color_palette` (5 colors with hex/name/weight).

## CI/CD

- `.github/workflows/download-bing-image.yml` — Runs daily at 08:17 UTC (`17 8 * * *`, plus `workflow_dispatch`). Requires `GITHUB_TOKEN` and `OPENAI_API_KEY`.
- `.github/workflows/ci.yml` — Runs syntax checks and `unittest` on pull requests and pushes to `main`.

## Branches

- `main` — Python source code, `static/` frontend, tests, and workflows
- `gh-pages` — Generated static site (force-pushed by build scripts)
