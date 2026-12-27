"""Page-supplied fonts must not make digit-map building burn unbounded CPU."""

from bosshunter.collection.platforms import boss_font


class _Glyph:
    def __init__(self, ops):
        self._ops = ops

    def draw(self, pen):
        pen.value = self._ops


class _GlyphSet(dict):
    def __getitem__(self, name):
        return dict.__getitem__(self, name)


def _ops(count):
    return [("lineTo", ((float(i), float(i % 7)),)) for i in range(count)]


def test_oversized_glyph_outline_is_skipped_not_normalized():
    glyph_set = _GlyphSet({"huge": _Glyph(_ops(boss_font._MAX_GLYPH_OPS + 1))})
    assert boss_font._glyph_signature(glyph_set, "huge") is None


def test_normal_digit_sized_outline_still_signed():
    glyph_set = _GlyphSet({"digit": _Glyph(_ops(24))})
    signature = boss_font._glyph_signature(glyph_set, "digit")
    assert signature is not None
    assert len(signature) == 24
