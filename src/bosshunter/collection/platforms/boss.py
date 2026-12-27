"""BOSS直聘 collector kept separate from the shared collection layer."""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import socket
import time
from ipaddress import IPv6Address, IPv6Network, ip_address
from dataclasses import dataclass, replace
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import httpx

from bosshunter.ai.prefilter import quick_score
from bosshunter.employment import (
    BOSS_INTERNSHIP_CARD, has_internship_card_tag, internship_config_error,
    internship_only, internship_rejection,
)
from bosshunter.browser import close_tab, evaluate, navigate, new_tab, scroll, wait_for_load
from bosshunter.cities import get_city_code, valid_boss_city_code
from bosshunter.collection.city_yield import CityYieldTracker, TERMINAL_CITIES, normalize_city_policy
from bosshunter.collection.base import CollectionError, CollectorHooks
from bosshunter.collection.models import JobCandidate, PlatformCollectionRequest, PlatformCollectionResult
from bosshunter.collection.platforms.boss_font import (
    JS_COLLECT_FONT_SOURCES,
    build_boss_digit_map,
    collect_font_sources,
    parse_font_face_urls,
)
from bosshunter.db import add_risk_event
from bosshunter.platform_safety import PlatformAccessGuard, PlatformSafetyStop
from bosshunter.throttle import PageThrottle


SEARCH_URL = "https://www.zhipin.com/web/geek/jobs?query={keyword}&city={city_code}"
JS_SEARCH_READY = """(() => Boolean(
    document.querySelector('.job-list-box, .job-list-container, .search-job-result, .search-job-list')
    && !document.querySelector('.job-list-loading, .loading-mask')
))()"""

BOSS_FILTER_OPTIONS: dict[str, dict[str, str]] = {
    "job_type": {"全职": "1901", "兼职": "1903", "实习": "1902"},
    "experience": {
        "经验不限": "101", "应届生": "102", "1年以内": "103", "1-3年": "104",
        "3-5年": "105", "5-10年": "106", "10年以上": "107", "在校生": "108",
    },
    "degree": {
        "学历不限": "201", "大专": "202", "本科": "203", "硕士": "204",
        "博士": "205", "高中": "206", "中专/中技": "208", "初中及以下": "209",
    },
    "scale": {
        "0-20人": "301", "20-99人": "302", "100-499人": "303",
        "500-999人": "304", "1000-9999人": "305", "10000人以上": "306",
    },
    "salary": {
        "3K以下": "402", "3-5K": "403", "5-10K": "404",
        "10-20K": "405", "20-50K": "406", "50K以上": "407",
    },
}
BOSS_FILTER_PARAMS = {
    "job_type": "jobType",
    "experience": "experience",
    "degree": "degree",
    "scale": "scale",
    "salary": "salary",
    "industry": "industry",
}
_FILTER_SEPARATOR = re.compile(r"[,，、;；]")

# BOSS's kanzhun-mix font displays U+E031..U+E03A as 0..9.
# textContent retains these glyph codes even though Chrome shows normal digits.
_BOSS_DIGITS = str.maketrans({chr(0xE031 + n): str(n) for n in range(10)})
_PRIVATE_GLYPH = re.compile(r"[\ue000-\uf8ff]")
# Digit mapping rebuilt from the font the page actually loaded: BOSS reshuffles
# the PUA mapping on every font load, so the static table above goes stale and
# silently decodes wrong digits. Rebuilt lazily per loaded font file.
_BOSS_DYNAMIC_DIGITS: dict[str, str] = {}
_FONT_FETCH_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Referer": "https://www.zhipin.com/",
}
# Stylesheet/font URLs come from page JS, so they are untrusted input: cap how
# much a single fetch may pull into memory (real BOSS CSS/fonts are far below
# these limits) and only fetch public https URLs (see _is_public_https_url).
_FONT_CSS_MAX_BYTES = 1 * 1024 * 1024
_FONT_MAX_BYTES = 4 * 1024 * 1024
# inet_aton-style numeric hosts ("127.1", "2130706433", "0x7f000001",
# "0177.0.0.1") resolve to IPs even though ip_address() rejects them.
_NUMERIC_HOST = re.compile(r"(?:0[xX][0-9a-fA-F]+|[0-9]+)(?:\.(?:0[xX][0-9a-fA-F]+|[0-9]+))*")


def _is_public_https_url(url: str) -> bool:
    """True only for https URLs whose host is not loopback/private/reserved.

    The URLs are collected from page JS, so a hostile or compromised page must
    not be able to aim this fetch at local services (blind SSRF). No domain
    allowlist: BOSS serves fonts from CDN hosts that may change. This checks
    the literal host only; a public hostname that resolves (or rebinds) to a
    private address at connect time is a residual DNS-rebinding TOCTOU risk
    that would need resolve-then-pin to close fully.
    """
    try:
        parsed = urlsplit(str(url or ""))
        host = (parsed.hostname or "").rstrip(".").lower()
    except ValueError:
        return False
    if parsed.scheme.lower() != "https" or not host:
        return False
    # Reject non-ASCII and percent-encoded hosts outright: httpx applies
    # UTS46/IDNA normalization, so e.g. full-width digits or U+3002 dots
    # would be folded back to "127.0.0.1"/"localhost" after this check.
    # Real CDN font hosts are plain ASCII, and failure degrades gracefully.
    if not host.isascii() or "%" in host:
        return False
    if host == "localhost" or host.endswith((".localhost", ".local")):
        return False
    try:
        address = ip_address(host)
    except ValueError:
        if not _NUMERIC_HOST.fullmatch(host):
            return True  # Ordinary hostname; see the rebinding note above.
        try:
            address = ip_address(socket.inet_ntoa(socket.inet_aton(host)))
        except (OSError, ValueError):
            return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    # Transition prefixes embed an IPv4 address (NAT64/6to4/Teredo) and some
    # report is_global even when the embedded address is private; a font CDN
    # is never reached via a literal transition address, so reject them.
    if isinstance(address, IPv6Address) and any(
        address in network
        for network in (
            IPv6Network("64:ff9b::/96"),
            IPv6Network("64:ff9b:1::/48"),
            IPv6Network("2002::/16"),
            IPv6Network("2001::/32"),
        )
    ):
        return False
    return address.is_global and not address.is_multicast


def _fetch_font_asset(url: str, max_bytes: int) -> bytes | None:
    """GET a page-supplied CSS/font URL with a hard size cap; None on failure.

    Streams the body and abandons the fetch as soon as it exceeds max_bytes,
    so an oversized response never lands in memory whole. Redirects are not
    followed (httpx default), so a public URL cannot bounce the fetch to a
    private one. Every failure returns None and the caller keeps the previous
    graceful-degradation behavior.
    """
    if not _is_public_https_url(url):
        return None
    try:
        with httpx.stream(
            "GET", url, timeout=10, trust_env=False, follow_redirects=False, headers=_FONT_FETCH_HEADERS
        ) as response:
            if response.status_code != 200:
                return None
            body = bytearray()
            for chunk in response.iter_bytes():
                if len(body) + len(chunk) > max_bytes:
                    return None
                body.extend(chunk)
            return bytes(body)
    except (httpx.HTTPError, httpx.InvalidURL):
        return None


def install_boss_digit_map(mapping: dict[str, str]) -> bool:
    """Install a font-derived digit mapping; True when it replaces the previous one."""
    fresh = {code: digit for code, digit in (mapping or {}).items()
             if (isinstance(code, str) and len(code) == 1
                     and isinstance(digit, str) and len(digit) == 1 and digit in "0123456789")}
    if not fresh or fresh == _BOSS_DYNAMIC_DIGITS:
        return False
    _BOSS_DYNAMIC_DIGITS.clear()
    _BOSS_DYNAMIC_DIGITS.update(fresh)
    return True


def decode_boss_text(value: Any) -> str:
    text = str(value or "")
    if _BOSS_DYNAMIC_DIGITS:
        text = text.translate({ord(code): digit for code, digit in _BOSS_DYNAMIC_DIGITS.items()})
    return text.translate(_BOSS_DIGITS).strip()


def _decode_fields(raw: dict) -> dict:
    return {key: decode_boss_text(value) if isinstance(value, str) else value
            for key, value in raw.items()}


def _card_tags(raw: Any) -> list[str]:
    """Decode card tag texts; tags are a list so _decode_fields skips them."""
    if not isinstance(raw, dict):
        return []
    return [decode_boss_text(tag) if isinstance(tag, str) else str(tag or "")
            for tag in (raw.get("tags") or [])]


_SALARY_DECODE_ACTIONS = ("stop", "skip_job")


def _salary_decode_failure_action(config: Any) -> str:
    """How to treat a BOSS salary font the decoder cannot map.

    BOSS remaps digits onto private-use codepoints and reshuffles that mapping
    on every font load, so an unknown font can never be guessed safely:
    ``stop`` (default) aborts the run instead of judging jobs by a salary we
    cannot read, while ``skip_job`` keeps collecting and leaves the salary
    empty so ``profile.filter_unparsed_salary`` decides as usual.
    """
    collection = config.get("collection") if isinstance(config, dict) else None
    value = collection.get("boss_salary_decode_failure") if isinstance(collection, dict) else None
    return value if value in _SALARY_DECODE_ACTIONS else "stop"


JS_VERIFY_INTERNSHIP_FILTER = """(() => {
    const selected = Array.from(document.querySelectorAll('.condition-filter-select [ka*="jobType"].active'));
    return new URL(location.href).searchParams.get('jobType') === '1902'
        && selected.length === 1
        && selected[0].textContent.trim() === '实习'
        && selected[0].getAttribute('ka').endsWith('-1902');
})()"""

JS_IS_SCROLL_LIST = "Boolean(document.querySelector('.page-jobs .job-list-container .rec-job-list'))"

JS_VERIFY_SEARCH_PAGE = """
(() => {
	const jobCards = document.querySelectorAll('.job-card-wrap').length;
	if (jobCards > 0) return JSON.stringify({ready: true, reason: 'job_cards_present'});
	const empty = document.querySelector('.job-empty-box');
	if (document.readyState === 'complete' && empty?.getClientRects().length
		&& empty.innerText.includes('没有找到相关职位')
		&& !document.querySelector('.job-list-loading, .loading-mask')) {
		return JSON.stringify({ready: true, reason: 'confirmed_empty_search', url: location.href});
	}
	const markers = [
		'.page-jobs', '.job-list-container', '.search-condition',
		'.condition-search', '.rec-job-list', '.job-search-sidebar',
		'.search-job-result', '.job-list',
	];
	for (const sel of markers) {
		if (document.querySelector(sel)) return JSON.stringify({ready: true, reason: 'structure_present'});
	}
	const title = String(document.title || '');
	if (/求职|找工作|招聘信息.*BOSS|BOSS直聘/.test(title) && document.body?.innerText?.length < 500) {
		return JSON.stringify({ready: false, reason: 'generic_shell_title'});
	}
	return JSON.stringify({ready: false, reason: 'no_search_structure'});
})()
"""
# Chrome can defer native scroll events in a hidden tab. The site's public
# scroll handler must run after moving the viewport to request the next batch.
JS_DISPATCH_LIST_SCROLL = "window.dispatchEvent(new Event('scroll'))"


def _filter_values(value: Any) -> list[str]:
    values = value if isinstance(value, list) else _FILTER_SEPARATOR.split(value) if isinstance(value, str) else []
    result: list[str] = []
    for item in values:
        cleaned = str(item or "").strip()
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def normalize_boss_search_filters(filters: Any) -> dict[str, list[str]]:
    """Keep only documented BOSS filter labels and numeric industry codes."""
    if not isinstance(filters, dict):
        return {}
    normalized: dict[str, list[str]] = {}
    for key in BOSS_FILTER_PARAMS:
        values = _filter_values(filters.get(key))
        if key == "industry":
            values = [value for value in values if re.fullmatch(r"\d{1,12}", value)]
        else:
            values = [value for value in values if value in BOSS_FILTER_OPTIONS[key]]
        if values:
            normalized[key] = values
    return normalized


def build_boss_filter_query(filters: Any) -> str:
    """Build an encoded query fragment without allowing arbitrary parameters."""
    query: dict[str, str] = {}
    for key, values in normalize_boss_search_filters(filters).items():
        encoded_values = values if key == "industry" else [BOSS_FILTER_OPTIONS[key][value] for value in values]
        query[BOSS_FILTER_PARAMS[key]] = ",".join(encoded_values)
    return urlencode(query)


def _matches_boss_search(url: Any, requested_url: str) -> bool:
    if not isinstance(url, str):
        return False
    actual, requested = urlsplit(url), urlsplit(requested_url)
    actual_query, requested_query = parse_qs(actual.query), parse_qs(requested.query)
    return (
        actual.scheme == requested.scheme
        and actual.netloc == requested.netloc
        and actual.path in {"/web/geek/job", "/web/geek/jobs"}
        and actual_query.get("page", ["1"]) == requested_query.get("page", ["1"])
        and all(actual_query.get(key) == value for key, value in requested_query.items())
    )


JS_EXTRACT_LIST = """
(() => {
    const wraps = document.querySelectorAll('.job-card-wrap');
    const jobs = [];
    wraps.forEach((wrap) => {
        const box = wrap.querySelector('.job-card-box') || wrap;
        const nameEl = box.querySelector('.job-name');
        const salaryEl = box.querySelector('.job-salary');
        const tags = box.querySelectorAll('.tag-list li');
        const companyEl = box.querySelector('.boss-name') || box.querySelector('.company-name');
        const locationEl = box.querySelector('.company-location');
        const href = nameEl ? nameEl.getAttribute('href') : '';
        if (!nameEl || !href) return;
        jobs.push({
            title: nameEl.textContent.trim(), salary: salaryEl ? salaryEl.textContent.trim() : '',
            experience: tags[0] ? tags[0].textContent.trim() : '',
            education: tags[1] ? tags[1].textContent.trim() : '',
            tags: Array.from(tags).map((t) => t.textContent.trim()).filter(Boolean),
            company: companyEl ? companyEl.textContent.trim() : '',
            location: locationEl ? locationEl.textContent.trim() : '', url: href
        });
    });
    return JSON.stringify(jobs);
})()
"""

# HR activity labels shown on a BOSS detail card, e.g. 在线 / 刚刚活跃 / 3日内活跃 / 2周内活跃 / 两天内活跃 / 半年前活跃.
# One pattern feeds both the label extraction and the name clean-up in JS_EXTRACT_DETAIL (and the tests), so they cannot drift.
HR_ACTIVE_PATTERN = "在线|刚刚活跃|今日活跃|本周活跃|本月活跃|半年前活跃|[0-9一二两三四五六七八九十]+(?:日|天|周|个?月)内活跃"

JS_EXTRACT_DETAIL = """
(() => {
    const info = {};
    info.title = document.querySelector('.info-primary .name h1')?.textContent?.trim()
        || document.querySelector('.name h1')?.textContent?.trim()
        // document.title is "<岗位>招聘_<公司>招聘-BOSS直聘": keep only the
        // job segment, never the whole page-title string with the company.
        || (() => {
            const segment = document.title.split('-')[0]?.split('_')[0]
                ?.replace(/招聘$/, '').trim() || '';
            return segment === 'BOSS直聘' ? '' : segment;
        })();
    info.salary = document.querySelector('.info-primary .salary')?.textContent?.trim()
        || document.querySelector('.salary')?.textContent?.trim() || '';
    const tagItems = document.querySelectorAll('.info-primary .tag-list span');
    const tagTexts = Array.from(tagItems).map(t => t.textContent.trim());
    info.experience = tagTexts[0] || '';
    info.education = tagTexts[1] || '';
    const pageText = [info.title, info.experience, document.querySelector('.job-sec-text')?.textContent || ''].join(' ');
    info.recruitment_type = /校招|校园招聘|应届|毕业生|管培生/.test(pageText)
        ? 'campus'
        : (/社招|社会招聘/.test(pageText) ? 'experienced' : 'unknown');
    info.jd = document.querySelector('.job-sec-text')?.textContent?.trim() || '';
    const companyLinks = document.querySelectorAll('.sider-company .company-info a');
    info.company = '';
    for (const link of companyLinks) {
        const text = link.textContent.trim();
        if (text && !text.includes('http')) { info.company = text; break; }
    }
    if (!info.company) {
        const titleMatch = document.title.match(/_(.+?)招聘/);
        info.company = titleMatch ? titleMatch[1] : '';
    }
    const companyTags = document.querySelectorAll('.sider-company .res-industry-item, .company-info-item');
    info.company_size = ''; info.company_industry = '';
    companyTags.forEach(tag => {
        const text = tag.textContent.trim();
        if (text.includes('人')) info.company_size = text;
        else if (!info.company_industry) info.company_industry = text;
    });
    // .job-boss-info holds the HR name and online tag; .boss-info-attr only holds "company · title".
    const bossCard = document.querySelector('.job-boss-info');
    const bossAttr = document.querySelector('.boss-info-attr');
    const cardLines = (bossCard?.innerText || '').split('\\n').map(line => line.trim()).filter(Boolean);
    const attrText = (bossAttr?.innerText || '').replace(/\\s+/g, ' ').trim();
    // Status tags (online / active time) can sit inside the name node; keep only the person's name.
    const nameNode = bossCard?.querySelector('.name') || bossAttr?.querySelector('.name');
    const nameText = nameNode ? (nameNode.firstChild?.nodeType === 3 ? nameNode.firstChild.textContent : nameNode.textContent) : '';
    info.hr_name = (nameText || (cardLines[0] || '').split(/\\s+/)[0] || '').trim()
        .replace(new RegExp('__HR_ACTIVE_PATTERN__', 'g'), '').trim();
    info.hr_title = bossCard?.querySelector('.title')?.textContent?.trim()
        || bossAttr?.querySelector('.title')?.textContent?.trim()
        || (attrText.includes('·') ? attrText.split('·').pop().trim() : '');
    info.hr_active = document.querySelector('.boss-active-time')?.textContent?.trim()
        || document.querySelector('.boss-online-tag')?.textContent?.trim() || '';
    if (!info.hr_active) {
        // An online HR has no .boss-active-time node; the status sits in the boss card text.
        const bossText = `${bossCard?.innerText || ''} ${attrText}`;
        const activeMatch = bossText.match(new RegExp('__HR_ACTIVE_PATTERN__'));
        info.hr_active = activeMatch ? activeMatch[0] : '';
    }
    info.url = window.location.pathname;
    return JSON.stringify(info);
})()
""".replace("__HR_ACTIVE_PATTERN__", HR_ACTIVE_PATTERN)

JS_DETECT_COLLECTION_RISK = """
(() => {
    const text = (document.body?.innerText || '').slice(0, 10000);
    const url = String(location.href || '');
    const title = String(document.title || '');
    const hasExpectedContent = Boolean(document.querySelector(
        '.job-card-wrap, .job-sec-text, .job-detail, .job-primary'
    ));
    const captcha = document.querySelector(
        '.geetest_panel, .captcha, [class*="captcha"], [id*="captcha"], iframe[src*="captcha"], iframe[src*="verify"]'
    );
    if (captcha) return JSON.stringify({risk: 'captcha', evidence: 'captcha_element'});
    if (/captcha|security-check|\\/verify/i.test(url)) return JSON.stringify({risk: 'captcha', evidence: 'captcha_url'});
    if (/\\/web\\/user\\/(?:login|\\?ka=header-login)/i.test(url)) return JSON.stringify({risk: 'login_required', evidence: 'login_url'});
    // Search filters may legitimately contain 403 or other error words.
    // Only explicit error paths and status parameters indicate a blocked URL.
    const pageUrl = new URL(url);
    const blockedPath = /(?:^|\\/)(?:403|forbidden|access-denied)(?:\\/|$)/i.test(pageUrl.pathname);
    const blockedStatus = Array.from(pageUrl.searchParams).some(([key, value]) =>
        /^(?:code|status|error|error_code|status_code)$/i.test(key)
        && /^(?:403|forbidden|access-denied)$/i.test(value)
    );
    if (blockedPath || blockedStatus) {
        return JSON.stringify({risk: 'blocked', evidence: 'blocked_url'});
    }
    if (/^(?:403(?:\\s+forbidden)?|forbidden|access denied|访问被拒绝|账号异常|账号受限)/i.test(title.trim())) {
        return JSON.stringify({risk: 'blocked', evidence: 'blocked_title'});
    }
    if (!hasExpectedContent && /验证码|安全验证|完成验证/.test(text)) {
        return JSON.stringify({risk: 'captcha', evidence: 'captcha_page'});
    }
    if (!hasExpectedContent && /(?:^|\\n)\\s*403(?:\\s+forbidden)?\\s*(?:\\n|$)|访问被拒绝|账号异常|账号受限/i.test(text)) {
        return JSON.stringify({risk: 'blocked', evidence: 'blocked_page'});
    }
    if (!hasExpectedContent && /操作频繁|访问频繁|请求频繁|稍后再试|频率限制/.test(text)) {
        return JSON.stringify({risk: 'rate_limit', evidence: 'rate_limit_page'});
    }
    return JSON.stringify({risk: null});
})()
"""


def _clean_detail_title(detail_title: object, candidate_title: str) -> str:
    """Keep a polluted detail title from overwriting the list-card title.

    When the detail h1 selectors miss, the extractor falls back to
    ``document.title``, whose shape is ``<岗位>招聘_<公司>招聘-BOSS直聘``
    (the company fallback in the same script relies on the
    ``_<公司>招聘`` segment). The whole string -- or the generic
    ``BOSS直聘`` shell title -- must not replace the clean list title:
    the company segment would leak into deal-breaker / internship /
    recruitment-type checks, storage and AI prompts. With no list title,
    recover the job segment before the first ``_``. A real h1 title
    (including bracketed directions) is kept, whitespace-collapsed.
    """
    candidate = " ".join(str(candidate_title or "").split())
    if not isinstance(detail_title, str):
        # A malformed payload field must not be str()-ed into a repr title.
        return candidate
    title = " ".join(detail_title.split())
    if title == "BOSS直聘" or re.fullmatch(r".+_.+招聘", title):
        if candidate:
            return candidate
        segment = re.sub(r"招聘$", "", title.split("_", 1)[0]).strip()
        return "" if segment == "BOSS直聘" else segment
    return title or candidate


def generate_boss_job_id(url: str) -> str:
    match = re.search(r"/job_detail/([^.]+)", str(url or ""))
    if match:
        return match.group(1)
    return hashlib.md5(str(url or "").encode()).hexdigest()[:16]


def _normalize_job_url(url: str) -> str:
    """Return the site-relative /job_detail/... path, or "" if not a BOSS job link.

    List extraction reads the literal href attribute, which may be relative,
    protocol-relative, or absolute; callers build the detail URL by prefixing
    the host, so anything else (foreign host, non-job path, other scheme)
    must be rejected instead of producing a malformed double-host URL.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme and parts.scheme not in ("http", "https"):
        return ""
    if parts.netloc and parts.netloc != "www.zhipin.com":
        return ""
    if not parts.path.startswith("/job_detail/"):
        return ""
    return parts.path + (f"?{parts.query}" if parts.query else "")


def _wait_or_stop(stop_event, seconds: float, sleep: Callable[[float], None] = time.sleep) -> bool:
    seconds = max(0.0, float(seconds))
    if stop_event is not None:
        return stop_event.wait(seconds)
    sleep(seconds)
    return False


def _positive_int(value: object, default: int) -> int:
    try:
        # YAML .inf/.nan are legal literals in hand-edited config;
        # int(inf) raises OverflowError, int(nan) raises ValueError.
        return max(int(value), 1)
    except (TypeError, ValueError, OverflowError):
        return default


def _bounded_float(value: object, default: float, minimum: float, maximum: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    # NaN slips through min/max unchanged and would silently disable the
    # delay multiplier; infinities still clamp to the bounds.
    if math.isnan(number):
        return default
    return min(max(number, minimum), maximum)


@dataclass
class BossBrowser:
    new_tab: Callable[..., str | None] = new_tab
    close_tab: Callable[[str], bool] = close_tab
    evaluate: Callable[..., Any] = evaluate
    navigate: Callable[..., bool] = navigate
    scroll: Callable[..., bool] = scroll
    wait_for_load: Callable[..., bool] = wait_for_load


class BossCollector:
    platform = "boss"

    def __init__(
        self,
        *,
        browser: BossBrowser | None = None,
        throttle_factory: Callable[..., Any] = PageThrottle,
        sleep: Callable[[float], None] = time.sleep,
        randint: Callable[[int, int], int] | None = None,
        config: dict[str, Any] | None = None,
        safety_conn: Any | None = None,
        clock: Callable = time.monotonic,
    ):
        self.browser = browser or BossBrowser()
        self.throttle_factory = throttle_factory
        self.sleep = sleep
        self.randint = randint or random.SystemRandom().randint
        self.config = config or {}
        self.safety_conn = safety_conn
        self.clock = clock

    @staticmethod
    def resolve_city_code(city: str, request: PlatformCollectionRequest) -> str | None:
        return valid_boss_city_code(request.city_codes.get(city)) or get_city_code(city)

    def collect(self, request: PlatformCollectionRequest, hooks: CollectorHooks) -> PlatformCollectionResult:
        type_config = {
            "profile": self.config.get("profile", {}),
            "platforms": {"boss": {"search": {"filters": request.filters}}},
        }
        if conflict := internship_config_error(type_config):
            return PlatformCollectionResult(self.platform, "failed", "internship_config_conflict", conflict)
        city_results: dict[str, dict] = {}
        active_city = ""
        tracker = None
        current_keyword = ""
        skipped_cities: set[str] = set()
        last_yield_reason = ""
        consumed_receipt = 0
        partial_cities: set[str] = set()
        policy = normalize_city_policy(request.city_yield_policy, default_enabled=False)
        if policy["enabled"] and hooks.last_save_receipt is None:
            raise CollectionError("missing_save_receipt", "城市产出检查需要可靠的新增成功回执")

        def make_result(*args, **kwargs):
            if len(args) > 2 and args[2] == "user_stopped" and getattr(hooks.stop_event, "reason", "") == "session_deadline":
                args = (*args[:2], "session_deadline", "持续采集会话已到期", *args[4:])
            return PlatformCollectionResult(*args, **kwargs, city_results=city_results)

        collection_cfg = self.config.get("collection", {}) if isinstance(self.config.get("collection"), dict) else {}
        delay_multiplier = _bounded_float(
            collection_cfg.get("collection_delay_multiplier", 1.5),
            1.5,
            1.0,
            5.0,
        )
        throttle = self.throttle_factory(
            delay_min=2.0 * delay_multiplier,
            delay_max=5.0 * delay_multiplier,
        )
        guard = PlatformAccessGuard(self.safety_conn, self.config, "collection", "boss") if self.safety_conn is not None else None
        search_limit = _positive_int(collection_cfg.get("daily_search_page_limit", 60), 60)
        detail_limit = _positive_int(collection_cfg.get("daily_detail_page_limit", 900), 900)
        failure_limit = _positive_int(collection_cfg.get("max_consecutive_page_failures", 3), 3)
        risk_pause_min = _positive_int(collection_cfg.get("risk_pause_min_minutes", 5), 5)
        risk_pause_max = max(
            risk_pause_min,
            _positive_int(collection_cfg.get("risk_pause_max_minutes", 10), 10),
        )
        # List cards can omit the type; defer only that check until the detail JD.
        list_config = {**self.config, "platforms": {
            **self.config.get("platforms", {}), "boss": {
                **self.config.get("platforms", {}).get("boss", {}), "search": {
                    **self.config.get("platforms", {}).get("boss", {}).get("search", {}), "filters": {},
                },
            },
        }}
        only_internships = internship_only(type_config)
        worker_target: str | None = None
        detail_worker: str | None = None
        page_failures = 0
        seen_jobs = 0
        incomplete_combos = 0
        empty_shell_pages = 0
        empty_searches = 0
        undecodable_salary: set[str] = set()
        salary_decode_action = _salary_decode_failure_action(self.config)

        def limited(reason: str) -> PlatformCollectionResult:
            return make_result(
                self.platform, "completed_with_shortage", reason,
                (
                    "BOSS 采集暂时暂停：此前检测到风险提示，请稍后重试。"
                    if reason == "persistent_risk_lock"
                    else f"BOSS 采集已达安全上限：{reason}"
                ),
            )

        def risk(kind: str, evidence: str = "") -> PlatformCollectionResult:
            labels = {
                "captcha": "BOSS 采集检测到验证码",
                "blocked": "BOSS 当前采集页连续检测到请求拦截（不代表账号封禁）",
                "rate_limit": "BOSS 采集检测到频率限制",
                "login_required": "BOSS 登录状态已失效",
            }
            pause_minutes = self.randint(risk_pause_min, risk_pause_max)
            label = labels.get(kind, "BOSS 采集检测到风险")
            evidence_note = f"；证据 {evidence}" if evidence else ""
            if self.safety_conn is not None:
                add_risk_event(
                    self.safety_conn,
                    f"collection_{kind}",
                    f"{label}{evidence_note}；冷却 {pause_minutes} 分钟",
                )
            if guard is not None:
                guard.lock(kind, minutes=pause_minutes)
            return make_result(
                self.platform,
                "blocked",
                kind,
                f"{label}{evidence_note}；本轮已停止，冷却 {pause_minutes} 分钟后可重新开始",
            )

        def inspect_risk(target_id: str) -> dict[str, str] | None:
            raw = self.browser.evaluate(target_id, JS_DETECT_COLLECTION_RISK)
            try:
                value = json.loads(raw) if isinstance(raw, str) else (raw or {})
            except (json.JSONDecodeError, TypeError):
                value = {}
            if not isinstance(value, dict) or not value.get("risk"):
                return None
            return {
                "kind": str(value.get("risk")),
                "evidence": str(value.get("evidence") or "unspecified"),
            }

        def confirm_risk(target_id: str) -> dict[str, str] | None:
            first = inspect_risk(target_id)
            if first is None:
                return None
            if wait(1.0 * delay_multiplier):
                return {"kind": "user_stopped", "evidence": ""}
            second = inspect_risk(target_id)
            if second is None or second["kind"] != first["kind"]:
                return None
            return second

        def page_failure_stop() -> PlatformCollectionResult:
            if self.safety_conn is not None:
                add_risk_event(
                    self.safety_conn,
                    "collection_consecutive_page_failures",
                    "BOSS 连续页面失败，本轮采集已结束；未写入账号风险锁",
                )
            return make_result(
                self.platform,
                "completed_with_shortage",
                "consecutive_page_failures",
                "BOSS 连续页面失败，本轮采集已结束；其他平台可继续",
            )

        class ListStopped(Exception):
            def __init__(self, result: PlatformCollectionResult):
                self.result = result

        def read_list() -> list | None:
            raw = self.browser.evaluate(worker_target, JS_EXTRACT_LIST)
            try:
                jobs = json.loads(raw) if isinstance(raw, str) else raw
            except (json.JSONDecodeError, TypeError):
                return None
            return jobs if isinstance(jobs, list) else None

        def list_ids(jobs: list) -> set[str]:
            return {generate_boss_job_id(job["url"]) for job in jobs
                    if isinstance(job, dict) and job.get("url")}

        def advance_list(loaded_ids: set[str]) -> list:
            # The current /web/geek/jobs page ignores URL page=N. Keep its
            # list alive and let the site's own scroll handler load one batch.
            if guard is not None:
                guard.reserve("search_page", daily_limit=search_limit)
            self.browser.scroll(worker_target, direction="top")
            self.browser.scroll(worker_target, direction="bottom")
            self.browser.evaluate(worker_target, JS_DISPATCH_LIST_SCROLL)
            valid_list_seen = False
            for _ in range(10):
                if wait(0.5 * delay_multiplier):
                    raise ListStopped(make_result(self.platform, "stopped", "user_stopped", "用户已停止"))
                signal = inspect_risk(worker_target)
                if signal:
                    signal = confirm_risk(worker_target)
                    if signal:
                        if signal["kind"] == "user_stopped":
                            raise ListStopped(make_result(self.platform, "stopped", "user_stopped", "用户已停止"))
                        raise ListStopped(risk(signal["kind"], signal["evidence"]))
                jobs = read_list()
                valid_list_seen = valid_list_seen or isinstance(jobs, list)
                if isinstance(jobs, list):
                    schedule()
                if jobs is not None and list_ids(jobs) - loaded_ids:
                    new_jobs = [job for job in jobs if not isinstance(job, dict) or not job.get("url")
                                or generate_boss_job_id(job["url"]) not in loaded_ids]
                    loaded_ids.update(list_ids(jobs))
                    # Scroll loads one batch on the same search page: confirm the
                    # internship filter is still in effect before the batch is
                    # processed. DOM-only check; no extra request or quota.
                    if only_internships and self.browser.evaluate(worker_target, JS_VERIFY_INTERNSHIP_FILTER) is not True:
                        raise ListStopped(make_result(
                            self.platform, "completed_with_shortage", "internship_filter_not_applied",
                            "无法确认 BOSS 实习筛选已生效，已停止；请在网站核对职位类型后重试",
                        ))
                    return new_jobs
            if not valid_list_seen:
                raise ListStopped(make_result(self.platform, "failed", "list_parse_failed", "BOSS 滚动列表无法解析，需要检查页面"))
            hooks.on_parse_failed("BOSS 滚动后未出现新岗位，无法确认已加载下一批")
            raise ListStopped(make_result(
                self.platform, "completed_with_shortage", "search_page_not_advanced",
                "BOSS 滚动后未出现新岗位，已停止；未将重复列表计入扫描，可稍后继续采集",
            ))


        class CityYielded(Exception):
            pass

        def publish() -> None:
            if tracker is None:
                return
            state = tracker.snapshot()
            city_results[active_city] = state
            hooks.on_city_state(active_city, state)
            hooks.on_event(city_results=city_results, city_elapsed_ms=state["active_elapsed_ms"],
                           next_check_ms=state["next_check_ms"], city_new_total=state["new_total"],
                           last_window_new=state.get("last_window_new"))

        def finish_city(status: str, reason: str = "") -> None:
            if tracker is None:
                return
            tracker.state.update(status=status, reason_code=reason)
            start = request.keyword_start.get(active_city, 0)
            index = request.keywords.index(current_keyword) if current_keyword in request.keywords else start
            tracker.state["next_keyword_index"] = ((index + 1) if status in {"low_yield", "yielded_no_ids"} else (start + 1)) % len(request.keywords)
            publish()

        def yield_city(reason: str, status: str = "yielded_no_ids") -> None:
            nonlocal last_yield_reason
            check_limits()
            last_yield_reason = reason
            finish_city(status, reason)
            skipped_cities.add(active_city)
            hooks.on_event(reason_code=reason, message=f"BOSS {active_city}：{reason}，跳过本城剩余关键词，切换下一城市")
            raise CityYielded()

        def check_limits() -> None:
            if guard is not None:
                try:
                    guard.check_available("search_page", daily_limit=search_limit)
                    guard.check_available("detail_page", daily_limit=detail_limit)
                except PlatformSafetyStop as exc:
                    raise ListStopped(limited(exc.reason)) from exc

        def schedule() -> None:
            if hooks.stop_event is not None and hooks.stop_event.is_set():
                raise ListStopped(make_result(self.platform, "stopped", "user_stopped", "用户已停止"))
            if guard is not None:
                try:
                    guard.ensure_unlocked()
                except PlatformSafetyStop as exc:
                    raise ListStopped(limited(exc.reason)) from exc
            if tracker is None:
                return
            if not hooks.can_checkpoint():
                raise CollectionError("persistence_error", "存在未解决的保存失败，采集已停止")
            if policy["enabled"] and tracker.elapsed_ms() >= tracker.state["next_check_ms"]:
                check_limits()
            decision = tracker.evaluate_due()
            if decision == "timing_gap":
                publish()
                raise ListStopped(make_result(self.platform, "stopped", "timing_gap", "采集计时中断，请检查运行环境后继续"))
            if decision == "low_yield":
                yield_city("low_yield", "low_yield")
            publish()

        def wait(seconds: float) -> bool:
            remaining = seconds
            while remaining > 0:
                step = min(remaining, 1.0)
                if _wait_or_stop(hooks.stop_event, step, self.sleep):
                    return True
                remaining -= step
            return False

        combos: list[tuple[str, str, str]] = []
        resolved_codes: set[str] = set()
        for city in request.cities:
            city_code = self.resolve_city_code(city, request)
            if not city_code:
                hooks.on_event(phase="searching", city=city, reason_code="no_valid_city", message=f"未识别的 BOSS 城市：{city}")
                continue
            if city_code in resolved_codes:
                continue
            resolved_codes.add(city_code)
            saved_city = hooks.city_state(city)
            if saved_city.get("status") in TERMINAL_CITIES:
                city_results[city] = saved_city
                continue
            cursor = request.keyword_start.get(city, 0)
            ordered_keywords = request.keywords[cursor:] + request.keywords[:cursor]
            for keyword in ordered_keywords:
                combos.append((city, city_code, keyword))
        if not combos:
            if city_results:
                return make_result(self.platform, "completed", "search_exhausted", "本轮城市均已处理")
            return make_result(
                self.platform, "completed_with_shortage", "no_valid_city", "没有有效的 BOSS 搜索组合"
            )

        if guard is not None:
            try:
                guard.ensure_unlocked()
            except PlatformSafetyStop as exc:
                return limited(exc.reason)

        try:
            for city, city_code, keyword in combos:
                if city in skipped_cities:
                    continue
                if city != active_city:
                    if tracker is not None and tracker.state["status"] == "running":
                        finish_city("partial" if active_city in partial_cities else "completed_scope")
                    active_city = city
                    tracker = CityYieldTracker(policy, hooks.city_state(city), clock=self.clock)
                    hooks.on_city_start(city, tracker)
                current_keyword = keyword
                try:
                    if hooks.stop_event is not None and hooks.stop_event.is_set():
                        return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                    # Only the explicitly resumed run supplies completed pages.
                    # New runs always start at page 1, regardless of older tasks.
                    start_page = hooks.completed_page(city, keyword) + 1
                    if start_page > request.max_pages:
                        hooks.on_event(phase="resuming", keyword=keyword, city=city,
                                       message="继续原任务：该搜索组合已完成")
                        continue
                    combo_complete = True
                    scroll_list = False
                    loaded_page = 0
                    loaded_ids: set[str] = set()
                    page_fingerprints: set[frozenset[str]] = set()
                    for page in range(start_page, request.max_pages + 1):
                        if hooks.stop_event is not None and hooks.stop_event.is_set():
                            return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                        schedule()
                        hooks.on_event(phase="loading_list", keyword=keyword, city=city, page=page)
                        search_url = SEARCH_URL.format(keyword=quote(keyword), city_code=city_code)
                        filter_query = build_boss_filter_query(request.filters)
                        if filter_query:
                            search_url += f"&{filter_query}"
                        if request.sort == "newest":
                            search_url += "&sortType=2"
                        if page > 1:
                            search_url += f"&page={page}"
                        try:
                            if scroll_list:
                                jobs = advance_list(loaded_ids)
                                loaded_page += 1
                            else:
                                if guard is not None:
                                    guard.reserve("search_page", daily_limit=search_limit)
                                opened = self.browser.new_tab(search_url, background=True) if worker_target is None else self.browser.navigate(worker_target, search_url)
                                if worker_target is None and opened:
                                    worker_target = str(opened)
                                if not opened or worker_target is None:
                                    combo_complete = False
                                    page_failures += 1
                                    hooks.on_parse_failed("无法打开 BOSS 搜索页")
                                    if page_failures >= failure_limit:
                                        return page_failure_stop()
                                    continue
                                if wait(3 * delay_multiplier):
                                    return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                                if not self.browser.wait_for_load(worker_target, timeout=10):
                                    combo_complete = False
                                    page_failures += 1
                                    hooks.on_parse_failed("BOSS 搜索页加载超时")
                                    if page_failures >= failure_limit:
                                        return page_failure_stop()
                                    continue
                                signal = confirm_risk(worker_target)
                                if signal and signal["kind"] == "user_stopped":
                                    return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                                if signal:
                                    return risk(signal["kind"], signal["evidence"])
                                if only_internships:
                                    if self.browser.evaluate(worker_target, JS_VERIFY_INTERNSHIP_FILTER) is not True:
                                        return make_result(
                                            self.platform, "completed_with_shortage", "internship_filter_not_applied",
                                            "无法确认 BOSS 实习筛选已生效，已停止；请在网站核对职位类型后重试",
                                        )
                                self._refresh_font_digits(worker_target)
                                scroll_list = self.browser.evaluate(worker_target, JS_IS_SCROLL_LIST) is True
                                jobs = read_list()
                                if scroll_list and jobs:
                                    loaded_page = 1
                                    loaded_ids = list_ids(jobs)
                                    # A resumed scroll list must be reconstructed from
                                    # its first batch; completed batches aren't processed again.
                                    while loaded_page < page:
                                        jobs = advance_list(loaded_ids)
                                        loaded_page += 1
                        except PlatformSafetyStop as exc:
                            return limited(exc.reason)
                        except ListStopped as exc:
                            if exc.result.reason_code == "search_page_not_advanced":
                                yield_city(exc.result.reason_code)
                            return exc.result
                        if not isinstance(jobs, list):
                            combo_complete = False
                            page_failures += 1
                            hooks.on_parse_failed("BOSS 列表解析失败")
                            if page_failures >= failure_limit:
                                return page_failure_stop()
                            continue
                        page_failures = 0
                        if not jobs:
                            # An empty extraction alone does not prove the search is exhausted.
                            signal = confirm_risk(worker_target)
                            if signal and signal["kind"] == "user_stopped":
                                return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                            if signal:
                                return risk(signal["kind"], signal["evidence"])
                            page_state = self.browser.evaluate(worker_target, JS_VERIFY_SEARCH_PAGE)
                            try:
                                verified = json.loads(page_state) if isinstance(page_state, str) else page_state
                            except (json.JSONDecodeError, TypeError):
                                verified = None
                            confirmed_empty = isinstance(verified, dict) and verified.get("reason") == "confirmed_empty_search"
                            if confirmed_empty and _matches_boss_search(verified.get("url"), search_url):
                                empty_searches += 1
                                hooks.on_event(message=f"BOSS {city} · {keyword}：没有找到相关职位")
                                combo_complete = combo_complete and hooks.can_checkpoint()
                                if combo_complete:
                                    # An explicit empty page exhausts this keyword's remaining pages.
                                    hooks.on_page_complete(city, keyword, request.max_pages)
                                break
                            combo_complete = False
                            if isinstance(verified, dict) and not verified.get("ready"):
                                empty_shell_pages += 1
                                hooks.on_event(message=f"BOSS 搜索页未加载岗位列表（疑似 CDP 导航空壳页：{verified.get('reason', 'unknown')}）")
                                break
                            if confirmed_empty or self.browser.evaluate(worker_target, JS_SEARCH_READY) is not True:
                                return make_result(self.platform, "failed", "list_load_unconfirmed", "BOSS 空列表尚未可靠加载，等待检查")
                            yield_city("no_jobs_for_search")
                        fingerprint = frozenset(list_ids(jobs))
                        if fingerprint and fingerprint in page_fingerprints:
                            hooks.on_parse_failed("BOSS 翻页未生效：岗位 ID 与之前页面完全相同")
                            signal = confirm_risk(worker_target)
                            if signal and signal["kind"] == "user_stopped":
                                return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                            if signal:
                                return risk(signal["kind"], signal["evidence"])
                            yield_city("repeated_search_page")
                        if fingerprint:
                            page_fingerprints.add(fingerprint)
                        schedule()
                        seen_jobs += len(jobs)
                        for raw in jobs:
                            schedule()
                            if hooks.stop_event is not None and hooks.stop_event.is_set():
                                return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                            salary_source = str(raw.get("salary") or "") if isinstance(raw, dict) else ""
                            raw = _decode_fields(raw) if isinstance(raw, dict) else raw
                            if (isinstance(raw, dict) and salary_source
                                    and _PRIVATE_GLYPH.search(str(raw.get("salary") or ""))
                                    and self._refresh_font_digits(worker_target)):
                                raw["salary"] = decode_boss_text(salary_source)
                            candidate = self._list_candidate(raw, city, city_code, keyword)
                            if not candidate:
                                combo_complete = False
                                hooks.on_parse_failed("BOSS 列表岗位缺少有效链接")
                                continue
                            if not hooks.on_list_candidate(candidate):
                                continue
                            # The internship-only search has passed
                            # JS_VERIFY_INTERNSHIP_FILTER above, so a card tag such
                            # as 「X天/周」/「X个月」 is trustworthy internship evidence.
                            if only_internships and has_internship_card_tag(_card_tags(raw)):
                                candidate = replace(candidate, employment_source=BOSS_INTERNSHIP_CARD)
                            if _PRIVATE_GLYPH.search(candidate.salary):
                                if salary_decode_action != "skip_job":
                                    hooks.on_parse_failed("BOSS 薪资包含未识别的字体字符")
                                    return make_result(
                                        self.platform, "completed_with_shortage", "salary_decode_failed",
                                        "BOSS 薪资字体暂时无法解析，已停止；未将岗位判为薪资不匹配",
                                    )
                                # Never keep a number we could not decode: an empty
                                # salary lets filter_unparsed_salary decide instead
                                # of dropping the whole run or storing garbage.
                                undecodable_salary.add(candidate.source_job_id)
                                raw["salary"] = ""
                                candidate = replace(candidate, salary="")
                                hooks.on_event(
                                    message="BOSS 薪资字体无法解析，已按配置保留该岗位（薪资留空）"
                                )
                            score, filter_reason = quick_score(raw, list_config) if self.config else (100, "")
                            if score <= 0:
                                hooks.on_event(message=f"BOSS 列表预筛：{filter_reason}", increment_filtered=True, filtered_candidate=candidate)
                                continue
                            schedule()
                            if throttle.wait(hooks.stop_event):
                                return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                            schedule()
                            detail_url = f"https://www.zhipin.com{candidate.url}"
                            try:
                                if guard is not None:
                                    guard.reserve("detail_page", daily_limit=detail_limit)
                            except PlatformSafetyStop as exc:
                                return limited(exc.reason)
                            if scroll_list:
                                opened = self.browser.new_tab(detail_url, background=True) if detail_worker is None else self.browser.navigate(detail_worker, detail_url)
                                if opened and detail_worker is None:
                                    detail_worker = str(opened)
                                detail_target = detail_worker
                            else:
                                opened = self.browser.navigate(worker_target, detail_url)
                                detail_target = worker_target
                            if not opened or not detail_target:
                                combo_complete = False
                                page_failures += 1
                                hooks.on_parse_failed("无法打开 BOSS 详情页")
                                if page_failures >= failure_limit:
                                    return page_failure_stop()
                                continue
                            if wait(2 * delay_multiplier):
                                return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                            self.browser.wait_for_load(detail_target, timeout=10)
                            signal = confirm_risk(detail_target)
                            if signal and signal["kind"] == "user_stopped":
                                return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                            if signal:
                                return risk(signal["kind"], signal["evidence"])
                            schedule()
                            detail_result = self.browser.evaluate(detail_target, JS_EXTRACT_DETAIL)
                            try:
                                detail = json.loads(detail_result) if detail_result else None
                            except (json.JSONDecodeError, TypeError):
                                detail = None
                            if not isinstance(detail, dict):
                                combo_complete = False
                                page_failures += 1
                                hooks.on_parse_failed("BOSS 详情解析失败")
                                if page_failures >= failure_limit:
                                    return page_failure_stop()
                                continue
                            page_failures = 0
                            detail_salary_source = str(detail.get("salary") or "")
                            merged = self._merge_detail(candidate, detail, detail_url)
                            if (_PRIVATE_GLYPH.search(merged.salary)
                                    and _PRIVATE_GLYPH.search(detail_salary_source)
                                    and self._refresh_font_digits(detail_target)):
                                merged = replace(merged, salary=decode_boss_text(detail_salary_source).strip())
                            if _PRIVATE_GLYPH.search(merged.salary):
                                if merged.source_job_id in undecodable_salary or salary_decode_action == "skip_job":
                                    if merged.source_job_id not in undecodable_salary:
                                        hooks.on_event(
                                            message="BOSS 详情薪资字体无法解析，已按配置保留该岗位（薪资留空）"
                                        )
                                    merged = replace(merged, salary="")
                                else:
                                    hooks.on_parse_failed("BOSS 详情薪资包含未识别的字体字符")
                                    return make_result(
                                        self.platform, "completed_with_shortage", "salary_decode_failed",
                                        "BOSS 薪资字体暂时无法解析，已停止；未将岗位判为薪资不匹配",
                                    )
                            if not merged.title or not merged.company or not merged.url or not merged.jd:
                                combo_complete = False
                                hooks.on_parse_failed("BOSS 详情缺少职位、公司、链接或 JD")
                                continue
                            type_reason = internship_rejection(merged.as_job_record(), type_config)
                            if type_reason:
                                hooks.on_event(message=type_reason, increment_filtered=True, filtered_candidate=merged)
                                continue
                            should_continue = hooks.on_candidate(merged)
                            if hooks.last_save_receipt is not None:
                                receipt = hooks.last_save_receipt()
                                if receipt.get("sequence", 0) <= consumed_receipt:
                                    raise CollectionError("invalid_save_receipt", "保存回执序号无效")
                                consumed_receipt = receipt["sequence"]
                                if receipt.get("inserted"):
                                    if receipt.get("job_id") != merged.storage_id or receipt.get("search_city") != city:
                                        raise CollectionError("invalid_save_receipt", "保存回执城市或岗位不匹配")
                                    if not receipt.get("recorded"):
                                        tracker.record_inserted(merged.storage_id, receipt["event_elapsed_ms"])
                            if not should_continue:
                                return make_result(self.platform, "completed", "callback_stopped", "采集回调已停止")
                            schedule()
                        if not hooks.can_checkpoint():
                            combo_complete = False
                        if combo_complete:
                            hooks.on_page_complete(city, keyword, page)
                        if page < request.max_pages and wait(0.2 * delay_multiplier):
                            return make_result(self.platform, "stopped", "user_stopped", "用户已停止")
                    if not combo_complete:
                        incomplete_combos += 1
                        partial_cities.add(city)
                except CityYielded:
                    incomplete_combos += 1
                    continue
                except ListStopped as exc:
                    return exc.result
            if tracker is not None and tracker.state["status"] == "running":
                finish_city("partial" if active_city in partial_cities else "completed_scope")
        finally:
            try:
                if tracker is not None and tracker.state["status"] == "running":
                    tracker.state["status"] = "interrupted"
                    publish()
            finally:
                if detail_worker:
                    self.browser.close_tab(detail_worker)
                if worker_target:
                    self.browser.close_tab(worker_target)
        if not seen_jobs:
            if empty_shell_pages > 0:
                return PlatformCollectionResult(
                    self.platform, "completed_with_shortage", "cdp_empty_shell",
                    f"BOSS 本轮未读取到岗位，{empty_shell_pages} 个搜索页缺少岗位列表 DOM（CDP 导航可能触发平台反爬空壳页）。"
                    "建议：在同一 Chrome 中手动打开搜索页确认岗位正常显示；或尝试重新采集。",
                )
            if empty_searches and not incomplete_combos:
                return make_result(
                    self.platform, "completed_with_shortage", "no_jobs_for_search", "BOSS 本轮检查的搜索条件没有匹配岗位",
                )
            return make_result(
                self.platform, "completed_with_shortage", last_yield_reason or "no_jobs_extracted",
                "BOSS 本轮未读取到岗位，请检查搜索页是否加载完成、登录状态及搜索条件",
            )
        if incomplete_combos:
            return make_result(
                self.platform, "completed_with_shortage", last_yield_reason or "incomplete_search",
                f"BOSS 本轮搜索结束，{incomplete_combos} 个搜索组合未完整读取，可再次采集",
            )
        return make_result(self.platform, "completed", "search_exhausted", "BOSS 本轮搜索已结束")

    def _refresh_font_digits(self, target_id: str) -> bool:
        """Rebuild the digit mapping from the font the tab actually loaded.

        Never raises and never interrupts collection: on any failure the
        previous static-table behavior stands and residual PUA glyphs keep
        flowing into the existing salary_decode_failed handling."""
        try:
            urls, css_sources = collect_font_sources(self.browser.evaluate(target_id, JS_COLLECT_FONT_SOURCES))
            css = chr(10).join(source for source in css_sources if not source.startswith("http"))
            for href in [source for source in css_sources if source.startswith("http")][:3]:
                content = _fetch_font_asset(href, _FONT_CSS_MAX_BYTES)
                if content:
                    css += chr(10) + content.decode("utf-8", errors="replace")
            for url in (urls + [found for found in parse_font_face_urls(css) if found not in urls])[:3]:
                content = _fetch_font_asset(url, _FONT_MAX_BYTES)
                if not content:
                    continue
                if install_boss_digit_map(build_boss_digit_map(content)):
                    return True
        except Exception:
            return False
        return False

    @staticmethod
    def _list_candidate(raw: Any, city: str, city_code: str, keyword: str) -> JobCandidate | None:
        if not isinstance(raw, dict):
            return None
        raw = _decode_fields(raw)
        url = _normalize_job_url(str(raw.get("url") or "").strip())
        if not url:
            return None
        return JobCandidate(
            platform="boss",
            source_job_id=generate_boss_job_id(url),
            title=str(raw.get("title") or "").strip(),
            company=str(raw.get("company") or "").strip(),
            salary=str(raw.get("salary") or "").strip(),
            city=city,
            city_code=city_code,
            experience=str(raw.get("experience") or "").strip(),
            education=str(raw.get("education") or "").strip(),
            url=url,
            source_keyword=keyword,
        )

    @staticmethod
    def _merge_detail(candidate: JobCandidate, detail: dict[str, Any], detail_url: str) -> JobCandidate:
        detail = _decode_fields(detail)
        return JobCandidate(
            platform="boss",
            source_job_id=candidate.source_job_id,
            title=_clean_detail_title(detail.get("title"), candidate.title),
            company=str(detail.get("company") or candidate.company).strip(),
            salary=str(detail.get("salary") or candidate.salary).strip(),
            city=candidate.city,
            city_code=candidate.city_code,
            experience=str(detail.get("experience") or candidate.experience).strip(),
            education=str(detail.get("education") or candidate.education).strip(),
            recruitment_type=str(detail.get("recruitment_type") or "unknown").strip(),
            jd=str(detail.get("jd") or "").strip(),
            hr_name=str(detail.get("hr_name") or "").strip(),
            hr_title=str(detail.get("hr_title") or "").strip(),
            hr_active=str(detail.get("hr_active") or "").strip(),
            company_size=str(detail.get("company_size") or "").strip(),
            company_industry=str(detail.get("company_industry") or "").strip(),
            url=detail_url,
            source_keyword=candidate.source_keyword,
            employment_source=candidate.employment_source,
        )
