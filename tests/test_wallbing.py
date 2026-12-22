import io
import json
import os
import ssl
import subprocess
import tempfile
import unittest
from unittest import mock

from PIL import Image

import backfill
import build_gallery
import color_extract
import gallery_common
import tag_images


class TestColorExtraction(unittest.TestCase):
    def test_all_css_colors_mapped_without_duplicates(self):
        css_names = set(color_extract.CSS_COLORS.keys())
        bucket_list = [name for _label, _hex, names in color_extract.COLOR_BUCKETS for name in names]
        self.assertEqual(len(bucket_list), len(set(bucket_list)), "Duplicate color names in COLOR_BUCKETS")
        bucket_names = set(bucket_list)
        self.assertEqual(css_names - bucket_names, set(), "Unmapped CSS colors found")
        self.assertEqual(bucket_names - css_names, set(), "Unknown color names in COLOR_BUCKETS")

    def test_extract_palette_shape(self):
        img = Image.new("RGB", (80, 80), color=(30, 95, 168))
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        palette = color_extract.extract_palette(buf.getvalue())
        self.assertGreaterEqual(len(palette), 1)
        first = palette[0]
        self.assertTrue(first["hex"].startswith("#") and len(first["hex"]) == 7)
        self.assertIn(first["name"], color_extract.CSS_COLORS)
        self.assertGreater(first["w"], 0)


class TestGalleryCommonAndHelpers(unittest.TestCase):
    def test_thumb_url_and_slug(self):
        uhd = "https://www.bing.com/th?id=OHR.Hamnoy_EN-US3177203529_UHD.jpg"
        self.assertEqual(
            gallery_common.thumb_url(uhd),
            "https://www.bing.com/th?id=OHR.Hamnoy_EN-US3177203529_400x240.jpg",
        )
        self.assertEqual(build_gallery.slug_from_bing_url(uhd), "Hamnoy_EN-US3177203529_UHD")
        self.assertEqual(build_gallery.base_name("Hamnoy_EN-US3177203529_UHD"), "Hamnoy")

    def test_ssl_context_enforces_verification(self):
        ctx = gallery_common.ssl_context()
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)

    def test_dedup_and_purge_invalid(self):
        entries = {
            "BadSlug": {"date": "2026-12-01", "title": "Bad", "bing_url": "https://example.com/a.jpg"},
            "Fox_EN-US200_UHD": {"date": "2026-12-02", "title": "Fox", "bing_url": "https://example.com/b.jpg"},
            "Fox_EN-US100_UHD": {"date": "2026-12-02", "title": "Fox", "bing_url": "https://example.com/c.jpg"},
        }
        build_gallery.purge_invalid(entries)
        build_gallery.dedup(entries)
        self.assertEqual(list(entries.keys()), ["Fox_EN-US100_UHD"])


class TestBuildSafety(unittest.TestCase):
    def _clone(self, url, deploy):
        with mock.patch.object(build_gallery, "DEPLOY_DIR", deploy), \
                mock.patch.object(build_gallery, "repo_url", return_value=url):
            build_gallery.clone_gh_pages()

    def test_clone_failure_stops_instead_of_starting_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            deploy = os.path.join(tmp, "deploy")
            with self.assertRaises(SystemExit):
                self._clone(os.path.join(tmp, "unreachable.git"), deploy)
            self.assertFalse(os.path.exists(os.path.join(deploy, ".git")))

    def test_missing_branch_still_starts_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote = os.path.join(tmp, "remote.git")
            deploy = os.path.join(tmp, "deploy")
            subprocess.run(["git", "init", "--bare", remote], check=True, capture_output=True)
            self._clone(remote, deploy)
            self.assertTrue(os.path.exists(os.path.join(deploy, ".git")))

    def test_bing_title_keeps_parentheses(self):
        api = {"images": [{
            "urlbase": "/th?id=OHR.Casa_EN-US123",
            "url": "/th?id=OHR.Casa_EN-US123_1920x1080.jpg&rf=x.jpg&pid=hp",
            "fullstartdate": "202612200800",
            "copyright": "Casa do Penedo (House of the Rock) in Portugal (© Someone/Getty Images)",
        }]}
        entries = {}
        with mock.patch.object(build_gallery, "fetch_json", return_value=api):
            build_gallery.merge_bing_api(entries)
        self.assertEqual(entries["Casa_EN-US123_UHD"]["title"], "Casa do Penedo (House of the Rock) in Portugal")


class TestRegions(unittest.TestCase):
    URL = "https://www.bing.com/th?id=OHR.{}_UHD.jpg"

    def _add(self, entries, market, day, title, image):
        names = build_gallery.index_by_name(entries)
        build_gallery.add_photo(entries, names, market, day, title, self.URL.format(image))

    def test_local_day_uses_the_regions_own_date(self):
        self.assertEqual(build_gallery.local_day("202612210800"), "2026-12-21")  # US
        self.assertEqual(build_gallery.local_day("202612211500"), "2026-12-22")  # Japan

    def test_same_photo_in_another_region_is_listed_once(self):
        entries = {}
        self._add(entries, "ja-JP", "2026-12-20", "狐", "Fox_JA-JP1")
        self._add(entries, "en-GB", "2026-12-20", "Fox", "Fox_EN-GB2")
        self._add(entries, "en-US", "2026-12-21", "Red fox", "Fox_EN-US3")
        self.assertEqual(list(entries), ["Fox_JA-JP1_UHD"])
        entry = entries["Fox_JA-JP1_UHD"]
        self.assertEqual(entry["regions"], ["GB", "JP", "US"])
        self.assertEqual((entry["date"], entry["title"], entry["title_local"]), ("2026-12-21", "Red fox", "狐"))

    def test_regional_copy_keeps_us_date_and_title(self):
        entries = {"Fox_EN-US1_UHD": {"date": "2026-12-20", "title": "Red fox", "bing_url": self.URL.format("Fox_EN-US1")}}
        self._add(entries, "de-DE", "2026-12-21", "Fuchs", "Fox_DE-DE2")
        entry = entries["Fox_EN-US1_UHD"]
        self.assertEqual((entry["date"], entry["title"], entry["regions"]), ("2026-12-20", "Red fox", ["DE", "US"]))

    def test_daily_feed_does_not_undo_a_translated_title(self):
        entries = {}
        self._add(entries, "ja-JP", "2026-12-20", "狐", "Fox_JA-JP1")
        reply = {"titles": [{"number": 0, "english": "Fox"}]}
        with mock.patch.object(tag_images, "post_chat", return_value=reply) as call:
            tag_images.translate_titles(entries, "key")
            tag_images.translate_titles(entries, "key")
        call.assert_called_once()
        self._add(entries, "ja-JP", "2026-12-20", "狐", "Fox_JA-JP1")
        self.assertEqual(entries["Fox_JA-JP1_UHD"]["title"], "Fox")
        self.assertEqual(entries["Fox_JA-JP1_UHD"]["title_local"], "狐")

    def test_untranslated_titles_are_retried_and_unchanged_ones_are_not(self):
        entries = {}
        self._add(entries, "es-ES", "2026-12-20", "Sevilla", "Seville_ES-ES1")
        self._add(entries, "ja-JP", "2026-12-20", "狐", "Fox_JA-JP1")
        self._add(entries, "en-GB", "2026-12-20", "Owl", "Owl_EN-GB1")
        with mock.patch.object(tag_images, "post_chat", side_effect=[
            {"titles": [{"number": 0, "english": "Sevilla"}]}, OSError("down"),
        ]) as call:
            tag_images.translate_titles(entries, "key")
            tag_images.translate_titles(entries, "key")
        self.assertEqual(call.call_args.args[1]["messages"][1]["content"], "0. 狐")
        self.assertEqual(entries["Fox_JA-JP1_UHD"]["title"], "狐")
        self.assertNotIn("title_checked", entries["Fox_JA-JP1_UHD"])

    def test_backfill_corrects_dates_and_adds_only_live_photos(self):
        entries = {"Fox_EN-US1_UHD": {"date": "2021-07-05", "title": "Fox", "bing_url": self.URL.format("Fox_EN-US1")}}
        rows = [
            ("en-US", "2021-07-04", "Red fox", "OHR.Fox_EN-US1"),
            ("en-US", "2019-01-01", "Owl", "OHR.Owl_EN-US2"),
            ("de-DE", "2021-07-04", "Fuchs", "OHR.Fox_DE-DE3"),
            ("de-DE", "2022-01-01", "Weg", "OHR.Gone_DE-DE4"),
        ]
        live = {"OHR.Owl_EN-US2": "https://www.bing.com/th?id=OHR.Owl_EN-US2_1920x1080.jpg", "OHR.Gone_DE-DE4": None}
        with mock.patch.object(backfill, "collect", return_value=rows), \
                mock.patch.object(backfill, "live_url", side_effect=live.__getitem__):
            backfill.run(entries)
        self.assertEqual(sorted(entries), ["Fox_EN-US1_UHD", "Owl_EN-US2_1920x1080"])
        self.assertEqual(entries["Fox_EN-US1_UHD"]["date"], "2021-07-04")
        self.assertEqual(entries["Fox_EN-US1_UHD"]["regions"], ["DE", "US"])


class TestBuildOutputs(unittest.TestCase):
    def test_catalog_search_and_browse_consistency(self):
        entries = {
            "Aurora_EN-US111_UHD": {
                "date": "2026-12-20",
                "title": "Aurora over Norway",
                "bing_url": "https://www.bing.com/th?id=OHR.Aurora_EN-US111_UHD.jpg",
                "tags": {
                    "subject": ["aurora", "landscape"],
                    "season": "winter",
                    "country": "Norway",
                    "region": "Scandinavia",
                    "time_of_day": "night",
                    "mood": "mystical",
                    "keywords": ["northern lights", "sky"],
                    "search_text": "aurora borealis norway winter night",
                    "color_palette": [{"hex": "#1E5FA8", "name": "steel blue", "w": 0.6}],
                },
            },
            "Owls_EN-US222_UHD": {
                "date": "2026-12-19",
                "title": "Pair of owls",
                "bing_url": "https://www.bing.com/th?id=OHR.Owls_EN-US222_UHD.jpg",
                "tags": {
                    "subject": ["bird"],
                    "season": "autumn",
                    "country": "Canada",
                    "region": "North America",
                    "time_of_day": "dusk",
                    "mood": "serene",
                    "keywords": ["two", "owls", "forest"],
                    "search_text": "pair of snowy owls canada",
                    "color_palette": [{"hex": "#8D6E3E", "name": "wheat", "w": 0.5}],
                },
            },
        }

        old_deploy = build_gallery.DEPLOY_DIR
        try:
            with tempfile.TemporaryDirectory() as tmp:
                build_gallery.DEPLOY_DIR = tmp
                build_gallery.build_index(entries)
                build_gallery.build_search_index(entries)
                build_gallery.build_browse_index(entries)

                for fname in ("index.html", "style.css", "app.js", "catalog.json", "search.json", "browse.json"):
                    self.assertTrue(os.path.isfile(os.path.join(tmp, fname)), f"Missing {fname}")

                with open(os.path.join(tmp, "catalog.json")) as f:
                    catalog = json.load(f)
                with open(os.path.join(tmp, "search.json")) as f:
                    search_texts = json.load(f)
                with open(os.path.join(tmp, "browse.json")) as f:
                    browse = json.load(f)

                self.assertEqual(len(catalog), 2)
                self.assertEqual(len(search_texts), 2)
                self.assertEqual(catalog[0]["s"], "Aurora_EN-US111_UHD")
                self.assertNotIn("q", catalog[0])
                self.assertIn("aurora borealis", search_texts[0])

                # Integer indices in browse.json match catalog.json positions
                self.assertEqual(browse["country"]["Norway"], [0])
                self.assertEqual(browse["country"]["Canada"], [1])
                self.assertEqual(browse["color_bucket"]["Blue"], [0])
                self.assertEqual(browse["color_bucket"]["Brown"], [1])
                self.assertEqual(browse["subject"]["two_animals"], [1])
        finally:
            build_gallery.DEPLOY_DIR = old_deploy


class TestTagValidation(unittest.TestCase):
    def test_validate_tags_filters_unknown_subjects_and_caps(self):
        raw = {
            "subject": ["ocean", "not_a_real_subject", "landscape", "mountain", "forest"],
            "season": "summer",
            "country": "Japan",
            "region": "East Asia",
            "time_of_day": "day",
            "mood": "serene",
            "ai_description": "Coastal view.",
            "search_text": "japan ocean",
            "keywords": [f"kw{i}" for i in range(25)],
        }
        cleaned = tag_images.validate_tags(raw)
        self.assertEqual(cleaned["subject"], ["ocean", "landscape", "mountain"])
        self.assertEqual(len(cleaned["keywords"]), 20)

    def test_null_strings_aliases_and_unknown_values_are_cleaned(self):
        tags = {"country": "null", "season": "winter", "time_of_day": "null", "mood": "playful", "region": "Alps"}
        gallery_common.normalize_tag_values(tags)
        self.assertEqual(
            tags, {"country": None, "season": "winter", "time_of_day": None, "mood": None, "region": "Alps"},
        )
        for alias, country in gallery_common.COUNTRY_ALIASES.items():
            tags = {"country": alias}
            gallery_common.normalize_tag_values(tags)
            self.assertEqual(tags["country"], country)
            self.assertIn(country, gallery_common.COUNTRY_TO_CONTINENT)

    def test_missing_thumbnail_leaves_entry_untagged_for_retry(self):
        entries = {"Fox_EN-US1_UHD": {"title": "Fox", "bing_url": "https://example.com/Fox_UHD.jpg"}}
        with mock.patch.object(tag_images, "download_thumbnail", return_value=None), \
                mock.patch.object(tag_images, "call_openai") as call:
            self.assertEqual(tag_images.tag_untagged_entries(entries, "key", progress_file=None), (0, 1))
        call.assert_not_called()
        self.assertNotIn("tags", entries["Fox_EN-US1_UHD"])


if __name__ == "__main__":
    unittest.main()
