"""unicode-range forms that cover the PUA block must reach the font download.

The salary font is only fetched when its unicode-range is recognised as
covering the private-use block; a missed form means the dynamic digit map is
never rebuilt and decoding silently falls back to the stale static table.
"""

import json
from unittest import TestCase

from bosshunter.collection.platforms import boss_font


class CoversPrivateUseTest(TestCase):
    def test_explicit_pua_forms_still_match(self):
        for range_text in ("U+E031", "U+E031-U+E03A", "U+E031-E03A", "u+e000-f8ff"):
            with self.subTest(range_text=range_text):
                self.assertTrue(boss_font._covers_private_use(range_text))

    def test_spanning_and_default_ranges_match(self):
        # No endpoint sits inside the PUA block, yet the interval covers it.
        # U+0-10FFFF is also how a browser serialises a face whose
        # unicode-range was never declared.
        for range_text in ("U+0-10FFFF", "U+0000-FFFF", "U+D000-F000", "U+0-FF, U+E000-F8FF"):
            with self.subTest(range_text=range_text):
                self.assertTrue(boss_font._covers_private_use(range_text))

    def test_wildcard_ranges_match(self):
        for range_text in ("U+E03?", "U+E0??", "U+????"):
            with self.subTest(range_text=range_text):
                self.assertTrue(boss_font._covers_private_use(range_text))

    def test_non_pua_ranges_do_not_match(self):
        for range_text in (
            "U+0000-00FF",
            "U+10000-1FFFF",
            # Five hex digits: a supplementary codepoint, not U+E000.
            "U+E0000",
            "U+F900-FAFF",
            # Reversed / invalid tokens cover nothing.
            "U+F8FF-E000",
            "U+110000-120000",
            "",
        ):
            with self.subTest(range_text=range_text):
                self.assertFalse(boss_font._covers_private_use(range_text))


class FontUrlSelectionTest(TestCase):
    def test_collect_font_sources_keeps_default_range_face(self):
        raw = json.dumps({
            "faces": [
                {"src": 'url("https://cdn.example.com/mix.woff2")', "range": "U+0-10FFFF"},
                {"src": 'url("https://cdn.example.com/latin.woff2")', "range": "U+0000-00FF"},
            ],
            "sheets": [],
            "inline": [],
        })
        urls, _ = boss_font.collect_font_sources(raw)
        self.assertEqual(["https://cdn.example.com/mix.woff2"], urls)

    def test_explicit_pua_face_outranks_broad_faces(self):
        # The caller only downloads the first few candidates, so a face that
        # explicitly targets the PUA block must not be crowded out by faces
        # whose broad range merely happens to span it.
        raw = json.dumps({
            "faces": [
                {"src": 'url("https://cdn.example.com/broad.woff2")', "range": "U+0-10FFFF"},
                {"src": 'url("https://cdn.example.com/pua.woff2")', "range": "U+E031-E03A"},
            ],
            "sheets": [],
            "inline": [],
        })
        urls, _ = boss_font.collect_font_sources(raw)
        self.assertEqual(
            ["https://cdn.example.com/pua.woff2", "https://cdn.example.com/broad.woff2"],
            urls,
        )

    def test_parse_font_face_urls_spanning_wildcard_and_default(self):
        css = (
            "@font-face{font-family:a;src:url(https://cdn/span.woff2);unicode-range:U+0000-FFFF;}"
            "@font-face{font-family:b;src:url(https://cdn/wild.woff2);unicode-range:U+E03?;}"
            # No unicode-range declaration: CSS defaults to U+0-10FFFF.
            "@font-face{font-family:c;src:url(https://cdn/default.woff2);}"
            "@font-face{font-family:d;src:url(https://cdn/latin.woff2);unicode-range:U+0000-00FF;}"
        )
        # The explicit PUA (wildcard) rule comes first; broad/default rules
        # follow in stylesheet order, and the latin-only rule is dropped.
        self.assertEqual(
            ["https://cdn/wild.woff2", "https://cdn/span.woff2", "https://cdn/default.woff2"],
            boss_font.parse_font_face_urls(css),
        )

    def test_parse_font_face_urls_ignores_pua_text_outside_unicode_range(self):
        # A PUA-looking string in the URL must not resurrect a latin-only rule.
        css = (
            "@font-face{font-family:latin;src:url(https://cdn/U+E031.woff2);"
            "unicode-range:U+0000-00FF;}"
        )
        self.assertEqual([], boss_font.parse_font_face_urls(css))
