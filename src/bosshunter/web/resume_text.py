"""Pure text helpers for resume preview and storage."""

from __future__ import annotations

import re
import unicodedata

_ANSI_CSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_BIDI_CONTROLS = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_KEPT_CONTROLS = frozenset("\t\n\r")


def sanitize_resume_text(text: str) -> str:
	"""Strip control/bidi characters PDF extractors or uploads may carry.

	ANSI escape sequences are removed whole so no ``[31m`` residue remains;
	other Cc controls (NUL, BEL, DEL, C1, ...) and bidi embedding/override/
	isolate controls are dropped so previewed text matches stored text.
	Tab/newline structure, ZWJ emoji sequences and CJK punctuation are kept.
	Pure: no I/O.
	"""
	clean = _ANSI_CSI_RE.sub("", str(text))
	return "".join(
		char
		for char in clean
		if char in _KEPT_CONTROLS
		or (char not in _BIDI_CONTROLS and unicodedata.category(char) != "Cc")
	)


def resume_cache_buster(mtime: float) -> str:
	"""Return a second-precision cache token from mtime. Pure: no I/O."""
	return str(int(mtime))
