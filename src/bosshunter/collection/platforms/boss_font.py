"""Dynamic decoding for BOSS's obfuscated salary font.

BOSS maps the digits 0-9 onto private-use-area codepoints and reshuffles that
mapping every time the page loads a fresh font file, so a static translation
table silently decodes wrong digits once the mapping moves. This module reads
the font the tab actually loaded: the collector asks the tab for its loaded
font faces (with a stylesheet scan as fallback), downloads the font file, and
rebuilds the mapping by comparing each private-use glyph's outline with the
glyphs bound to the ASCII digits in the same font.
"""

from __future__ import annotations

import io
import json
import re
from typing import Any

_PUA_MIN = 0xE000
_PUA_MAX = 0xF8FF
_ASCII_DIGITS = "0123456789"

# BOSS lists obfuscated glyphs inside the private use area block.
# One unicode-range token: a single codepoint (U+E031), an interval
# (U+E031-E03A, also written U+E031-U+E03A), or a wildcard (U+E03?). The
# trailing lookahead keeps an over-long token such as U+00E0312 from being
# truncated into a PUA codepoint it does not name.
_RANGE_TOKEN = re.compile(
	r"[Uu]\+([0-9A-Fa-f?]{1,6})(?:\s*-\s*(?:[Uu]\+)?([0-9A-Fa-f]{1,6}))?(?![0-9A-Fa-f?])"
)
_UNICODE_RANGE_DECL = re.compile(r"unicode-range\s*:([^;}]+)", re.IGNORECASE)
_FONT_URL = re.compile(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)")
_STYLESHEET_URL = re.compile(r"^https?://")
_MAX_CODEPOINT = 0x10FFFF

JS_COLLECT_FONT_SOURCES = """
(() => {
	const faces = [];
	try {
		document.fonts.forEach((face) => {
			faces.push({src: String(face.src || ''), range: String(face.unicodeRange || '')});
		});
	} catch (err) {}
	const sheets = [];
	try {
		document.querySelectorAll('link[rel="stylesheet"][href]').forEach((link) => sheets.push(link.href));
	} catch (err) {}
	const inline = [];
	try {
		document.querySelectorAll('style').forEach((tag) => inline.push(String(tag.textContent || '')));
	} catch (err) {}
	return JSON.stringify({faces, sheets, inline});
})()
"""


def _range_interval(start_text: str, end_text: str) -> tuple[int, int] | None:
	"""The codepoint interval one unicode-range token names, or None if invalid."""
	if "?" in start_text:
		# Wildcards replace trailing digits only and take no interval end.
		if end_text or not re.fullmatch(r"[0-9A-Fa-f]*\?+", start_text):
			return None
		low = int(start_text.replace("?", "0"), 16)
		high = min(int(start_text.replace("?", "F"), 16), _MAX_CODEPOINT)
	else:
		low = int(start_text, 16)
		high = int(end_text, 16) if end_text else low
	if low > _MAX_CODEPOINT or high > _MAX_CODEPOINT or high < low:
		return None
	return low, high


def _private_use_coverage(range_text: str) -> int:
	"""2 for a range inside the PUA block, 1 for a wider range spanning it, else 0.

	Checking only whether an endpoint lands in the block misses intervals
	that cover it from outside (U+0000-FFFF), wildcards (U+E03?) and the
	U+0-10FFFF a browser reports for a face with no declared range; each
	miss leaves decoding on the stale static digit table. The wider forms
	rank below an explicit PUA range so they cannot crowd it out of the
	caller's download cap.
	"""
	coverage = 0
	for start_text, end_text in _RANGE_TOKEN.findall(range_text or ""):
		interval = _range_interval(start_text, end_text)
		if interval is None:
			continue
		low, high = interval
		if high < _PUA_MIN or low > _PUA_MAX:
			continue
		if _PUA_MIN <= low and high <= _PUA_MAX:
			return 2
		coverage = 1
	return coverage


def _covers_private_use(range_text: str) -> bool:
	return _private_use_coverage(range_text) > 0


def _ranked_font_urls(candidates: list[tuple[int, str]]) -> list[str]:
	"""Deduplicated URLs, explicit-PUA ranges before merely spanning ones."""
	best: dict[str, int] = {}
	for coverage, url in candidates:
		if coverage > best.get(url, 0):
			best[url] = coverage
	return [url for rank in (2, 1) for url, coverage in best.items() if coverage == rank]


def _face_font_urls(faces: Any) -> list[str]:
	candidates: list[tuple[int, str]] = []
	for face in faces if isinstance(faces, list) else []:
		if not isinstance(face, dict):
			continue
		coverage = _private_use_coverage(str(face.get("range") or ""))
		if not coverage:
			continue
		match = _FONT_URL.search(str(face.get("src") or ""))
		if match:
			candidates.append((coverage, match.group(1)))
	return _ranked_font_urls(candidates)


def parse_font_face_urls(css: str) -> list[str]:
	"""Font URLs from @font-face rules whose unicode-range covers the PUA block.

	A rule with no unicode-range declaration defaults to U+0-10FFFF, so it
	covers the block too, but ranks below rules that target it explicitly.
	Only the declaration value counts: a PUA-looking string elsewhere in the
	rule (say, in the font URL) does not widen a latin-only range.
	"""
	candidates: list[tuple[int, str]] = []
	for block in re.findall(r"@font-face\s*\{[^}]*\}", css or ""):
		declarations = _UNICODE_RANGE_DECL.findall(block)
		if declarations:
			coverage = max(_private_use_coverage(value) for value in declarations)
		else:
			coverage = 1
		if not coverage:
			continue
		match = _FONT_URL.search(block)
		if match:
			candidates.append((coverage, match.group(1)))
	return _ranked_font_urls(candidates)


def collect_font_sources(evaluate_result: Any) -> tuple[list[str], list[str]]:
	"""Split the tab's answer into (font_urls, css_sources_for_fallback_scan)."""
	data: Any = evaluate_result
	if isinstance(data, str):
		try:
			data = json.loads(data)
		except json.JSONDecodeError:
			return [], []
	if not isinstance(data, dict):
		return [], []
	urls = _face_font_urls(data.get("faces"))
	css_sources: list[str] = [str(text) for text in data.get("inline") or [] if isinstance(text, str)]
	sheets = data.get("sheets")
	for href in sheets if isinstance(sheets, list) else []:
		if isinstance(href, str) and _STYLESHEET_URL.match(href):
			css_sources.append(href)
	return urls, css_sources


def _glyph_signature(glyph_set: Any, glyph_name: str) -> tuple | None:
	try:
		from fontTools.pens.recordingPen import DecomposingRecordingPen
	except ImportError:
		return None
	pen = DecomposingRecordingPen(glyph_set)
	try:
		glyph_set[glyph_name].draw(pen)
	except Exception:
		return None
	points: list[tuple[float, float]] = []
	for _operator, args in pen.value:
		for arg in args:
			if isinstance(arg, tuple) and len(arg) == 2:
				points.append((float(arg[0]), float(arg[1])))
	if len(points) < 3:
		return None
	min_x = min(point[0] for point in points)
	min_y = min(point[1] for point in points)
	span = max(max(point[0] for point in points) - min_x, max(point[1] for point in points) - min_y) or 1.0
	ops: list[tuple[str, tuple]] = []
	for operator, args in pen.value:
		normalized: list[tuple[float, float]] = []
		for arg in args:
			if arg is None:
				# fontTools marks the implied on-curve point of an
				# all-off-curve outline with None (qCurveTo's trailing
				# argument). The point-collection loop above skips it, so
				# skip it here too; returning None here would drop the whole
				# glyph from the dynamic map and fall back to the stale
				# static digit table.
				continue
			if not (isinstance(arg, tuple) and len(arg) == 2):
				return None
			normalized.append((
				round((float(arg[0]) - min_x) / span, 3),
				round((float(arg[1]) - min_y) / span, 3),
			))
		ops.append((operator, tuple(normalized)))
	return tuple(ops)


def build_boss_digit_map(font_bytes: bytes) -> dict[str, str]:
	"""Map private-use characters to the ASCII digits whose glyph outlines they copy.

	Requires the font to still bind the ASCII digit codepoints; a font that
	dropped them gives no in-font reference, so nothing is mapped and the
	caller keeps its previous behavior instead of guessing.
	"""
	try:
		from fontTools.ttLib import TTFont
	except ImportError:
		return {}
	font = None
	try:
		font = TTFont(io.BytesIO(font_bytes), fontNumber=0, lazy=True)
		cmap = font.getBestCmap()
		if not cmap:
			return {}
		glyph_set = font.getGlyphSet()
		digit_names: dict[str, str] = {}
		for digit in _ASCII_DIGITS:
			name = cmap.get(ord(digit))
			if name:
				digit_names[name] = digit
		if not digit_names:
			return {}
		signatures = {name: _glyph_signature(glyph_set, name) for name in digit_names}
		mapping: dict[str, str] = {}
		for code, glyph_name in cmap.items():
			if not (_PUA_MIN <= code <= _PUA_MAX):
				continue
			signature = _glyph_signature(glyph_set, glyph_name)
			if signature is None:
				continue
			for name, digit in digit_names.items():
				if signatures.get(name) == signature:
					mapping[chr(code)] = digit
					break
		return mapping
	except Exception:
		return {}
	finally:
		if font is not None:
			try:
				font.close()
			except Exception:
				pass
