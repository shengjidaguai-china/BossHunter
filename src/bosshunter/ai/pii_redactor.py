"""Resume PII redaction helpers for third-party cloud AI requests."""

from __future__ import annotations

from ipaddress import ip_address
import re
from urllib.parse import urlsplit

from bosshunter.ai.credentials import get_ai_base_url
from bosshunter.ai.local_cli import is_local_ai

_URL_SPAN_RE = re.compile(r"https?://[^\s)>）】]+", re.IGNORECASE)
_ID_CARD_RE = re.compile(
    r"(?<![0-9A-Za-z])[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])"
    r"(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![0-9A-Za-z])"
)
_EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}(?![\w.-])")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")

_STATIC_REPLACEMENTS = (
    (_ID_CARD_RE, "[身份证号已脱敏]"),
    (_EMAIL_RE, "[邮箱已脱敏]"),
    (_PHONE_RE, "[手机号已脱敏]"),
)


def _is_loopback_base_url(base_url: str | None) -> bool:
    if not base_url:
        return False
    try:
        hostname = urlsplit(str(base_url).strip()).hostname
    except ValueError:
        return False
    if not hostname:
        return False
    if hostname.lower() == "localhost":
        return True
    try:
        address = ip_address(hostname)
    except ValueError:
        return False
    return address.is_loopback or bool(
        getattr(address, "ipv4_mapped", None) and address.ipv4_mapped.is_loopback
    )


def should_redact_resume_pii(config: dict | None) -> bool:
    """Return True when resume PII should be redacted before sending to AI."""
    ai_cfg = config.get("ai") if isinstance(config, dict) else None
    if isinstance(ai_cfg, dict) and isinstance(ai_cfg.get("redact_resume_pii"), bool):
        return ai_cfg["redact_resume_pii"]
    if isinstance(config, dict) and is_local_ai(config):
        return False
    base_url = get_ai_base_url(config) if isinstance(config, dict) else None
    if _is_loopback_base_url(base_url):
        return False
    return True


def _next_placeholder(kind: str, idx: int, source_text: str) -> tuple[str, int]:
    while True:
        if kind == "id_card":
            token = f"IDCARD_REDACTED_{idx:04d}"
        elif kind == "email":
            token = f"redacted_email_{idx}@privacy.invalid"
        else:
            token = f"1990000{idx:04d}"
        idx += 1
        if token not in source_text:
            return token, idx


def _apply_redaction_preserving_urls(text: str, transform) -> str:
    """Apply PII pattern replacements only outside http/https URLs."""
    parts: list[str] = []
    last = 0
    for match in _URL_SPAN_RE.finditer(text):
        start, end = match.span()
        if start > last:
            parts.append(transform(text[last:start]))
        parts.append(match.group(0))
        last = end
    if last < len(text):
        parts.append(transform(text[last:]))
    return "".join(parts)


def redact_resume_pii(text: str, *, reversible: bool = False) -> tuple[str, dict[str, str]]:
    """Redact Chinese ID card numbers, email addresses, and mobile numbers.

    When ``reversible=True``, format-preserving placeholders are generated so
    tailored resumes can restore the original contact info locally.
    """
    if not text:
        return "", {}

    if not reversible:
        def _static_transform(segment: str) -> str:
            out = segment
            for pattern, placeholder in _STATIC_REPLACEMENTS:
                out = pattern.sub(placeholder, out)
            return out

        return _apply_redaction_preserving_urls(text, _static_transform), {}

    original_to_token: dict[str, str] = {}
    token_to_original: dict[str, str] = {}
    counters = {"id_card": 1, "email": 1, "phone": 1}

    def _replace_with_token(kind: str):
        def _replacer(match: re.Match[str]) -> str:
            original = match.group(0)
            existing = original_to_token.get(original)
            if existing is not None:
                return existing
            token, next_idx = _next_placeholder(kind, counters[kind], text)
            counters[kind] = next_idx
            original_to_token[original] = token
            token_to_original[token] = original
            return token

        return _replacer

    def _reversible_transform(segment: str) -> str:
        out = _ID_CARD_RE.sub(_replace_with_token("id_card"), segment)
        out = _EMAIL_RE.sub(_replace_with_token("email"), out)
        return _PHONE_RE.sub(_replace_with_token("phone"), out)

    redacted = _apply_redaction_preserving_urls(text, _reversible_transform)
    return redacted, token_to_original


def restore_resume_pii(text: str, mapping: dict[str, str]) -> str:
    """Restore reversible PII placeholders in generated resume content."""
    if not text or not mapping:
        return text

    restored = text
    for token, original in sorted(mapping.items(), key=lambda item: len(item[0]), reverse=True):
        if "@privacy.invalid" in token.lower():
            restored = re.sub(re.escape(token), lambda _: original, restored, flags=re.IGNORECASE)
        else:
            restored = restored.replace(token, original)
    return restored
