"""Shared constants and helpers for wallbing build and tagging scripts."""

import re
import ssl

THUMB_RE = re.compile(r"(_UHD\.jpg|_\d+x\d+\.jpg)", re.IGNORECASE)

SUBJECT_VOCAB = [
    "landscape", "mountain", "ocean", "lake", "river", "forest", "desert",
    "cave", "island", "city", "architecture", "bridge", "castle", "ruins",
    "animal", "bird", "flower", "garden", "farm", "snow", "ice", "aurora",
    "two_animals",
]


def thumb_url(bing_url):
    return THUMB_RE.sub("_400x240.jpg", bing_url)


def ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()
