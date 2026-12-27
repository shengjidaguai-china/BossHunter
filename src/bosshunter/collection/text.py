"""Platform-neutral cleanup for text sent to filters and AI prompts."""

from __future__ import annotations

import re


# C0/C1 controls (tab/newline excluded), DEL, bidi embedding/override/isolate
# controls, and lone surrogates. None are legitimate JD text; a lone surrogate
# (e.g. from a platform JSON payload) otherwise makes the cleaned JD fail
# UTF-8 encoding on SQLite insert and abort the whole collection run.
_UNSAFE_CHARS = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]"
)

_SOURCE_NOISE = (
    re.compile(r"\[\s*岗位(?:kanzhun)?职责\s*\]", re.IGNORECASE),
    re.compile(r"来自\s*(?:BOSS\s*直聘|智联招聘|前程无忧|51job)", re.IGNORECASE),
    re.compile(r"(?:本|该)职位(?:信息)?来源(?:于|[::：])\s*(?:BOSS\s*直聘|智联招聘|前程无忧|51job)", re.IGNORECASE),
)


def clean_job_description(value: object) -> str:
    """Remove known page-source boilerplate without rewriting JD facts."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = _UNSAFE_CHARS.sub("", text).strip()
    for pattern in _SOURCE_NOISE:
        text = pattern.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
