"""All-off-curve quadratic outlines must still produce digit signatures.

fontTools records the implied on-curve point of an all-off-curve contour as
a trailing None in qCurveTo. _glyph_signature used to give up on that None,
dropping the glyph from the dynamic PUA map and letting the stale static
table misdecode digits.
"""

import io
import unittest
from unittest import TestCase

from bosshunter.collection.platforms import boss_font

try:
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    HAVE_FONTTOOLS = True
except ImportError:
    HAVE_FONTTOOLS = False

# Four off-curve control points, no on-curve point (signature matches after
# normalization regardless of absolute size).
SQUARE_LOOP = ((100, 0), (100, 100), (0, 100), (0, 0))
# Three control points: topologically different from SQUARE_LOOP.
TRIANGLE_LOOP = ((100, 0), (50, 86), (0, 0))


def _off_curve_glyph(points):
    pen = TTGlyphPen(None)
    pen.qCurveTo(*points, None)
    pen.closePath()
    return pen.glyph()


def _build_font(digit_outlines, pua_assignments):
    """digits: {char: points}; PUA glyphs copy the outline of their digit."""
    glyphs = {".notdef": TTGlyphPen(None).glyph()}
    cmap = {}
    names = [".notdef"]
    for digit, points in digit_outlines.items():
        name = f"d{digit}"
        names.append(name)
        glyphs[name] = _off_curve_glyph(points)
        cmap[ord(digit)] = name
    for code, digit in pua_assignments.items():
        name = f"p{code}"
        names.append(name)
        glyphs[name] = _off_curve_glyph(digit_outlines[digit])
        cmap[code] = name
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(names)
    builder.setupCharacterMap(cmap)
    builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics({name: (500, 0) for name in names})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    # Without an explicit post table the reader renames glyphs to AGL names
    # (d0 → zero), which would break the d{digit} lookups in these tests.
    builder.setupPost()
    buffer = io.BytesIO()
    builder.save(buffer)
    return buffer.getvalue()


@unittest.skipUnless(HAVE_FONTTOOLS, "fontTools not installed")
class AllOffCurveSignatureTests(TestCase):
    def test_signature_survives_trailing_none(self):
        font_bytes = _build_font({"8": SQUARE_LOOP}, {})
        from fontTools.ttLib import TTFont

        font = TTFont(io.BytesIO(font_bytes))
        try:
            signature = boss_font._glyph_signature(font.getGlyphSet(), "d8")
        finally:
            font.close()
        self.assertIsNotNone(signature)

    def test_digit_map_matches_all_off_curve_pua_glyphs(self):
        # Each digit has its own outline, so each PUA copy must map back to
        # exactly that digit.
        font_bytes = _build_font(
            {"8": SQUARE_LOOP, "3": TRIANGLE_LOOP},
            {0xE000: "8", 0xE001: "3"},
        )
        mapping = boss_font.build_boss_digit_map(font_bytes)
        self.assertEqual(mapping.get(chr(0xE000)), "8")
        self.assertEqual(mapping.get(chr(0xE001)), "3")

    def test_unmatched_off_curve_pua_glyph_is_not_mapped(self):
        # The PUA glyph uses a topologically different off-curve outline
        # (triangle vs square loop), so it must not map to any digit.
        mapping = boss_font.build_boss_digit_map(_build_font_with_extra_pua())
        self.assertNotIn(chr(0xE002), mapping)


def _build_font_with_extra_pua():
    glyphs = {".notdef": TTGlyphPen(None).glyph(), "d8": _off_curve_glyph(SQUARE_LOOP), "px": _off_curve_glyph(TRIANGLE_LOOP)}
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "d8", "px"])
    builder.setupCharacterMap({ord("8"): "d8", 0xE002: "px"})
    builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics({name: (500, 0) for name in glyphs})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupPost()
    buffer = io.BytesIO()
    builder.save(buffer)
    return buffer.getvalue()


if __name__ == "__main__":
    unittest.main()
