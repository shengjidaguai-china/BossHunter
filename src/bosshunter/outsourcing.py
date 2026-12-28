"""Heuristic detection of outsourcing signals on scraped BOSS直聘 jobs."""

from __future__ import annotations

import json
import hashlib
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from functools import lru_cache

# Strong outsourcing signals — these phrases and the curated vendor list are
# treated as "confirmed outsourcing" by the UI (darker badge).
OUTSOURCING_KEYWORDS_HARD: tuple[str, ...] = (
    "外包",
    "驻场",
    "派遣",
    "劳务派遣",
    "人力外包",
    "IT外包",
    "人力资本",
    "人力咨询",
    "人力服务",
    "人力资源外包",
    "IT人力",
    "人力外包公司",
)

# Weaker signals — common in vendor copy but also in legitimate in-house roles.
# They still surface an orange "可能外包" badge but don't trigger the confirmed
# color unless a hard signal also fires.
OUTSOURCING_KEYWORDS_SOFT: tuple[str, ...] = (
    "解决方案",
    "技术服务",
    "出差",
    "现场",
    "国内领先",
    "服务提供商",
    "数字化转型",
    "定制化系统",
    "一站式服务",
    "为客户提供",
    "一体化",
    "晋升途径",
    "工作地点",
    "外派",
    "学信网",
)

# Known outsourcing / 人力外派 vendors. Matched against the `company` field only —
# these are unambiguous vendor names, not generic phrases, so we don't need to
# scan the JD.
OUTSOURCING_COMPANIES: tuple[str, ...] = (
    "博朗软件",
    "中软国际",
    "东软集团",
    "博彦科技",
    "中电金信",
    "法本信息",
    "浙大网新",
    "奥博杰天",
    "浪潮",
    "软通动力",
    "福瑞博德",
    "信必优",
    "大展科技",
    "恒生电子",
    "日电卓越软件",
    "大连华信",
    "中和软件",
    "新致软件",
    "艾斯克雷",
    "海隆软件",
    "大宇宙信息",
    "晟峰软件",
    "富士通信息",
    "NTTDATA",
    "宏智科技",
    "神州数码通用软件",
    "凌志软件",
    "音泰思",
    "微创软件",
    "开目佰钧成",
    "浩鲸智能",
    "诚迈科技",
    "润和软件",
    "ST 新海",
    "慧博云通",
    "天源迪科",
    "上海思芮",
    "塔塔",
    # 2026-07-31 社区补充：覆盖华南/华北/华东常见 IT 外包厂商
    "上海易立德信息技术股份有限公司",
    "博悦科创",
    "海万科技",
    "深圳市先进数通融安信息技术",
    "深圳宝润兴业",
    "润杨金融",
    "深圳雁联技术",
    "上海易宝软件有限公司",
    "睿信天和",
    "小草互联",
    "拓维信息",
    "上海中软华腾软件系统有限公司",
    "懿华软件",
    "深圳市金卫信",
    "深圳市集益创新信息技术有限公司",
    "深圳市德科信息技术有限公司",
    "深圳市布雷泽科技有限公司",
    "博彦科技（深圳）有限公司",
    "深圳市法本信息技术股份有限公司",
    "申朴信息",
    "深圳索信达数据技术有限公司",
    "纬创软件（北京）有限公司",
    "纬创软件（武汉）有限公司",
    "北京长亮合度信息技术有限公司",
    "深圳市长亮保泰信息科技有限公司",
    "深圳市长亮核心科技有限公司",
    "深圳市长亮科技股份有限公司",
    "深圳四方精创资讯股份有限公司北京分公司",
    "深圳四方精创资讯股份有限公司",
    "北京百胜扬软件技术有限公司",
    "北京新思软件技术有限公司",
    "马衡达信息技术（上海）有限公司",
    "上海彧求信息科技有限公司",
    "上海微创软件股份有限公司",
    "上海海万信息科技股份有限公司",
    "上海汉得信息技术股份有限公司",
    "上海艾融软件股份有限公司",
    "广州赛意信息科技股份有限公司",
    "深圳中科软科技信息系统有限公司",
    "深圳市易思博软件技术有限公司",
    "深圳市雁联计算系统有限公司",
    "深圳鹏开信息技术有限公司",
    "深圳市博奥特科技有限公司",
    "深圳银兴科技开发有限公司",
    "深圳兴融联科技有限公司",
    "深圳市紫川软件有限公司",
    "博彦科技股份有限公司",
    "华通科技有限公司",
    "中软国际有限公司",
    "前海泰坦科技（深圳）有限公司",
    "大展信息科技（深圳）有限公司",
    "软通动力信息技术（集团）有限公司",
    "南京绛门信息科技股份有限公司",
    "武汉佰钧成技术有限责任公司",
    "大连文思海辉信息技术有限公司",
    "西安华炎信息科技有限公司",
    "亿达信息技术有限公司 YIDATEC",
    "信必优(深圳)信息技术有限公司",
    "凯捷咨询(中国)有限公司",
    "印孚瑟斯技术（中国）有限公司",
    "信雅达系统工程股份有限公司",
    "深圳市脉山龙信息技术股份有限公司",
    "宇信科技",
    "厦门云之颠",
    "厦门诚迈科技",
    "京北方",
    "厦门真人力",
    "厦门赛意信息",
    "云锐人才服务",
    # 2026-07-31 社区补充（第二批）：按用户原文保留
    "外企德科",
    "文思海辉",
    "纬创软件",
    "科锐国际",
    "橙色魔方",
    "讯锡科技",
    "七凌科技",
    "网新新思",
    "人瑞集团",
    "神州新桥",
    "汉克时代",
    "旭阳软件",
    "金证股份",
    "法本",
    "神州信息",
    "龙通科技",
    "亿达信息",
    "拓维云创",
    "赛意信息",
    "汉得信息",
    "长亮科技",
    "睿服科技",
    "海万信息",
    "先进数通",
    "云盈网络",
    "上海微创",
    "易商数科",
    "华创云鼎",
    "紫川软件",
    "拓保软件",
    "新炬网络",
    "合生科技",
    "博奥特",
    "中科软",
    "源创科技",
    "兴融联",
    "亚信科技",
    "深圳易宝",
    "彩讯科技",
    "深圳拓保",
    "绛门科技",
    "合肥凯捷",
    "北京宇信科技集团",
    "江苏润和软件",
    "深圳大展信息科技",
    "深圳德科信息技术",
    "广州凯泽利",
    "武汉软帝联合科技",
    "深圳智慧盾",
    "浩鲸科技",
)

# Regex patterns lifted from the boss-outsourcing-tips project. Each entry is
# (compiled_pattern, display_name). The display name is what shows up in the
# matches list and the badge label when the pattern fires.
# Pattern source: 匹配od，但是忽略node. Preserved verbatim even though its `\b`
# boundaries make it mostly a no-op on Chinese text — kept for parity with the
# upstream rule set.
_OUTSOURCING_REGEX_RAW: tuple[tuple[str, str], ...] = (
    (r"\b(?!(?:node\b))w*odw*\b", "od"),
)
OUTSOURCING_REGEX: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), name)
    for pattern, name in _OUTSOURCING_REGEX_RAW
)

_SCAN_FIELDS = ("title", "company", "jd", "company_industry")


def match_keywords(text: str, keywords) -> list[str]:
    """Return the keywords that appear in text (case-insensitive substring).

    Only outer whitespace is stripped from each keyword — interior spaces are
    preserved (e.g. ``"ST 新海"`` stays two tokens apart).
    """
    if not text:
        return []
    haystack = str(text).lower()
    hits: list[str] = []
    for kw in keywords or ():
        cleaned = (kw or "").strip()
        if cleaned and cleaned.lower() in haystack:
            hits.append(cleaned)
    return hits


# Explicit denials such as 非外包 / 不接受外包、驻场 / 拒绝劳务派遣 name the
# hard signal only to rule it out; counting them would mark an in-house role
# as confirmed outsourcing. The coordinated form covers lists sharing one
# negation, and the 均/都 form covers 外包/驻场均不接受.
_HARD_NEGATION_PREFIX = (
    r"(?:请勿|不要|不得|不会|不能|不可|并非|不是|不属于|不接受|不涉及|不提供"
    r"|拒绝|谢绝|婉拒|禁止|严禁|杜绝|没有|无|非)"
)


def _strip_negated_hard_signals(text: str, keywords) -> str:
    cleaned = [kw.strip() for kw in keywords or () if isinstance(kw, str) and kw.strip()]
    if not cleaned:
        return text
    alternation = "|".join(re.escape(kw) for kw in sorted(cleaned, key=len, reverse=True))
    coordinated = rf"(?:{alternation})(?:\s*[/、和与及]\s*(?:{alternation}))*"
    pattern = re.compile(
        rf"{_HARD_NEGATION_PREFIX}\s*(?:任何|一切|相关)?\s*{coordinated}"
        rf"|{coordinated}\s*(?:均|都|一律)\s*(?:不接受|不涉及|不存在|没有|谢绝|拒绝)",
        re.IGNORECASE,
    )
    return pattern.sub(" ", text)


def _match_hard_keywords(text: str, keywords) -> list[str]:
    """Hard-keyword hits with explicitly negated mentions removed first."""
    if not text:
        return []
    return match_keywords(_strip_negated_hard_signals(str(text), keywords), keywords)


def match_regex(text: str, patterns) -> list[str]:
    """Return display names of regex patterns that match anywhere in text."""
    if not text:
        return []
    haystack = str(text)
    hits: list[str] = []
    for pattern, name in patterns or ():
        if pattern.search(haystack) and name not in hits:
            hits.append(name)
    return hits


# Negation prefixes for soft/structural mentions: "无需出差" / "无驻场补贴" /
# "不提供出差补贴" state the *absence* of the clue, so the mention must not
# count as suspected-outsourcing evidence. Deliberately conservative —
# "拒绝出差" (travel required, refusers need not apply) and "不定期出差"
# (negation not adjacent to the keyword) still count.
_SOFT_NEGATION_PREFIX = (
    r"(?:没有|不需要|不提供|不涉及|不包含|无需|无须|不用|不是|并非|不招"
    r"|未设|不含|无|没|不|非|免|零)"
)
_SOFT_NEGATION_LINK = r"(?:任何|前往|进行|提供|设有|包含|涉及|到|去|赴)?"


def _strip_negated_mentions(text: str, keywords) -> str:
    """Remove explicitly negated mentions of ``keywords`` from ``text``.

    Handles prefix negation (``无需到客户现场``), a shared-negation list
    (``无需出差和外派``) and suffix forms (``出差/外派均无``,
    ``出差补贴：无``). A bare trailing 无 is not stripped (``出差无补贴``
    still means travel happens), and neither is a comma-separated clause
    (``不出差，现场办公`` keeps the 现场 hit).
    """
    cleaned = []
    seen: set[str] = set()
    for kw in keywords or ():
        word = (kw or "").strip()
        if word and word.lower() not in seen:
            seen.add(word.lower())
            cleaned.append(word)
    if not text or not cleaned:
        return text
    # Longest first so 客户现场 is stripped whole instead of leaving 客户
    # behind for the inner 现场 soft keyword to match.
    alternation = "|".join(
        re.escape(word) for word in sorted(cleaned, key=len, reverse=True)
    )
    mention = rf"(?:{alternation})"
    shared_list = rf"{mention}(?:\s*[/和及与]\s*{mention})*"
    patterns = (
        rf"{_SOFT_NEGATION_PREFIX}{_SOFT_NEGATION_LINK}{shared_list}",
        rf"{shared_list}(?:均|都)(?:无|没有|不需要|不用)",
        rf"{mention}\s*[：:]\s*(?:无|没有|否)",
    )
    stripped = str(text)
    for pattern in patterns:
        stripped = re.sub(pattern, " ", stripped, flags=re.IGNORECASE)
    return stripped


def _match_soft_keywords(text: str, keywords) -> list[str]:
    """Soft-keyword hits, ignoring explicitly negated mentions.

    Negated L3 phrases are stripped too: ``无客户现场`` must not leave a
    bare 现场 soft hit behind.
    """
    if not text:
        return []
    strip_vocab = tuple(keywords or ()) + _L3_STRUCTURAL_JD
    return match_keywords(_strip_negated_mentions(text, strip_vocab), keywords)


def detect_outsourcing_signals(job: dict, deal_breakers: list[str] | None = None) -> dict:
    """Inspect a job record and return the outsourcing/deal_breaker signal bundle.

    Returns:
        outsourcing: True if any soft or hard signal fired
        outsourcing_confirmed: True if a hard signal (company name or hard
            keyword) also fired — the UI uses this to switch to a darker pill
        outsourcing_matches: ordered list — company hits first, then hard
            keywords, soft keywords, regex hits
        deal_breaker: True if any user-defined exclusion word hit
        deal_breaker_matches: sorted list of matched exclusion words
    """
    company_hits: list[str] = []
    hard_hits: list[str] = []
    soft_hits: list[str] = []
    regex_hits: list[str] = []
    db_hits: set[str] = set()

    company_value = job.get("company", "")
    for hit in match_keywords(company_value, OUTSOURCING_COMPANIES):
        if hit not in company_hits:
            company_hits.append(hit)

    for field in _SCAN_FIELDS:
        value = job.get(field, "")
        for hit in _match_hard_keywords(value, OUTSOURCING_KEYWORDS_HARD):
            if hit not in hard_hits:
                hard_hits.append(hit)
        for hit in _match_soft_keywords(value, OUTSOURCING_KEYWORDS_SOFT):
            if hit not in soft_hits:
                soft_hits.append(hit)
        for hit in match_regex(value, OUTSOURCING_REGEX):
            if hit not in regex_hits:
                regex_hits.append(hit)
        for hit in match_keywords(value, deal_breakers or ()):
            db_hits.add(hit)

    all_os_hits = company_hits + hard_hits + soft_hits + regex_hits
    confirmed = bool(company_hits) or bool(hard_hits)
    return {
        "outsourcing": bool(all_os_hits),
        "outsourcing_confirmed": confirmed,
        "outsourcing_matches": all_os_hits,
        "deal_breaker": bool(db_hits),
        "deal_breaker_matches": sorted(db_hits),
    }


# ---------------------------------------------------------------------------
# v1.9 multi-layer outsourcing detection
# ---------------------------------------------------------------------------
# Signal layers (ROADMAP §6 D15):
#   L0 company-name hit (strict whole-token)        → confirmed
#   L1 hard-keyword hit                              → confirmed
#   L2 soft-keyword hit                              → suspected
#   L3 structural clue (JD/title patterns)          → suspected (opt-in)
#   L4 HR reply-text evidence                        → confirmed (writes
#                                                       risk_events + user_marks;
#                                                       opt-in, default off)
#   L5 user mark (button)                            → confirmed (Phase 2)
# Industry categories and self-development claims do not cancel evidence.
# L4/L5 and cross-job propagation are not connected to persistence in this PR.


# L3 structural clue vocabulary. JD-only: "驻场补贴/项目奖金/出差补贴" are
# pay-structure tells that don't appear in in-house JD copy.
_L3_STRUCTURAL_JD: tuple[str, ...] = (
    "驻场补贴",
    "项目奖金",
    "出差补贴",
    "客户现场",
)

# L3 title clues are weak evidence only, not a verified employment type.
_L3_EMPLOYMENT_TITLE: tuple[str, ...] = (
    "6个月",
    "项目周期",
    "短期",
    "兼职",
)

@dataclass(frozen=True)
class Rules:
    """Merged detection rules (built-in defaults + user config override).

    Built by :func:`load_rules`. The dataclass is frozen so callers can
    treat it as a stable cache key (the scraper computes signals once per
    ``Rules`` instance and reuses the result across thousands of jobs).
    """

    enabled: bool
    companies: tuple[str, ...]
    keywords_hard: tuple[str, ...]
    keywords_soft: tuple[str, ...]
    detect_structural: bool
    use_reply_history: bool
    use_user_marks: bool
    forward_propagate_n: int


@lru_cache(maxsize=64)
def rules_version(rules: Rules) -> str:
    """Identify both the matcher revision and the effective configuration."""
    payload = json.dumps(asdict(rules), ensure_ascii=False, sort_keys=True)
    # v3: negated hard signals (非外包 etc.) no longer count as confirmed,
    # so rows persisted under v2 must be recomputed.
    return "outsourcing-v3:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
    # Distinct from the hard-signal negation bump in #574 (outsourcing-v3)
    # so stored rows recompute whichever of the two merges second.
    return "outsourcing-v3-soft:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_rules(config: dict | None) -> Rules:
    """Merge ``config['outsourcing_rules']`` with the built-in defaults.

    User lists are appended (not replaced) so the community-built vendor
    registry keeps growing. Disabled rule returns the same shape with
    empty keyword/vendor lists and ``enabled=False`` — callers short-
    circuit cleanly.
    """
    cfg = config or {}
    rules_cfg = cfg.get("outsourcing_rules", {}) if isinstance(cfg, dict) else {}
    if not isinstance(rules_cfg, dict):
        rules_cfg = {}
    enabled = _rule_bool(rules_cfg.get("enabled"), default=True)

    user_companies = _rule_strings(rules_cfg.get("companies_user"))
    user_hard = _rule_strings(rules_cfg.get("keywords_hard_user"))
    user_soft = _rule_strings(rules_cfg.get("keywords_soft_user"))

    companies = _dedup_preserve_order(OUTSOURCING_COMPANIES + user_companies)
    keywords_hard = _dedup_preserve_order(OUTSOURCING_KEYWORDS_HARD + user_hard)
    keywords_soft = _dedup_preserve_order(OUTSOURCING_KEYWORDS_SOFT + user_soft)

    return Rules(
        enabled=enabled,
        companies=companies,
        keywords_hard=keywords_hard,
        keywords_soft=keywords_soft,
        detect_structural=_rule_bool(rules_cfg.get("detect_structural"), default=True),
        use_reply_history=_rule_bool(rules_cfg.get("use_reply_history"), default=False),
        use_user_marks=_rule_bool(rules_cfg.get("use_user_marks"), default=True),
        forward_propagate_n=_rule_count(rules_cfg.get("forward_propagate_n")),
    )


def _rule_strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())


def _rule_bool(value: object, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"false", "off", "no", "0"}:
            return False
        if normalized in {"true", "on", "yes", "1"}:
            return True
    return default


def _rule_count(value: object) -> int:
    try:
        return max(2, int(value))
    except (TypeError, ValueError, OverflowError):
        return 2


def _dedup_preserve_order(items: tuple[str, ...]) -> tuple[str, ...]:
    """De-duplicate while keeping the first occurrence's position."""
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        if not it:
            continue
        if it in seen:
            continue
        seen.add(it)
        out.append(it)
    return tuple(out)


_TOKEN_RE = re.compile(r"[^一-鿿\w]+", re.UNICODE)
_LEGAL_SUFFIX_RE = re.compile(r"(?:股份有限公司|有限责任公司|有限公司)$")


def _company_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(value)).casefold()
    normalized = _TOKEN_RE.sub("", normalized)
    return _LEGAL_SUFFIX_RE.sub("", normalized)


def _match_company_strict(company: str, vendors: tuple[str, ...]) -> list[str]:
    """Match complete normalized names, allowing only common legal suffixes.

    Regional subsidiaries and trade names need explicit registry entries;
    a short name such as 法本 must never match 法本文化传媒有限公司.
    """
    if not company or not vendors:
        return []
    haystack = _company_key(company)
    if not haystack:
        return []
    hits: list[str] = []
    seen_keys: set[str] = set()
    for vendor in vendors:
        needle = _company_key(vendor)
        if not needle or needle in seen_keys:
            continue
        # Registry entries that differ only by a legal suffix (e.g.
        # 中软国际 / 中软国际有限公司) normalize to the same key; report
        # the vendor once instead of as two separate L0 matches.
        if needle == haystack:
            seen_keys.add(needle)
            hits.append(vendor)
    return hits


def _match_structural(job: dict) -> list[dict]:
    """L3 structural clues (suspected only).

    Use only fields actually persisted by the collectors. Title wording
    does not establish employment type and can only produce suspicion.
    """
    hits: list[dict] = []
    jd = job.get("jd", "") or ""
    for kw in match_keywords(
        _strip_negated_mentions(jd, _L3_STRUCTURAL_JD), _L3_STRUCTURAL_JD
    ):
        hits.append({"layer": "L3", "keyword": kw, "field": "jd"})
    title = job.get("title", "") or ""
    for kw in match_keywords(
        _strip_negated_mentions(title, _L3_EMPLOYMENT_TITLE),
        _L3_EMPLOYMENT_TITLE,
    ):
        hits.append({"layer": "L3", "keyword": kw, "field": "title"})
    return hits


def _dedup_layers(layers: list[dict]) -> list[str]:
    """De-duplicate layer ids in first-seen order."""
    seen: list[str] = []
    for m in layers:
        lid = m.get("layer")
        if lid and lid not in seen:
            seen.append(lid)
    return seen


def compute_outsourcing_columns(job: dict, rules: Rules) -> dict:
    """Compute the evidence snapshot and its effective rules version.

    Returns a dict with the column names (``outsourcing_level``,
    ``outsourcing_confirmed``, ``outsourcing_matches``,
    ``outsourcing_layers``) plus an explicit ``outsourcing_updated_at``
    set to a real UTC timestamp suitable for SQLite parameter binding.

    The matchers intentionally do not consume ``deal_breakers`` — those
    are user-config exclusion words independent of the outsourcing enum
    (kept orthogonal in the schema: a job can be ``deal_breaker=True``
    AND ``outsourcing_level=clean``).

    L4 reply-text, L5 user marks and cross-job propagation are not applied.
    """
    updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    if not rules.enabled:
        return {
            "outsourcing_level": "clean",
            "outsourcing_confirmed": 0,
            "outsourcing_matches": None,
            "outsourcing_layers": None,
            "outsourcing_updated_at": updated_at,
            "outsourcing_rules_version": rules_version(rules),
        }

    layers: list[dict] = []

    # L0 — strict company match
    for hit in _match_company_strict(job.get("company", ""), rules.companies):
        layers.append({"layer": "L0", "keyword": hit, "field": "company"})

    # L1 / L2 — keyword hit on the four scan fields
    for field in _SCAN_FIELDS:
        value = job.get(field, "") or ""
        for hit in _match_hard_keywords(value, rules.keywords_hard):
            if not _has_match(layers, field, hit, ("L0", "L1")):
                layers.append({"layer": "L1", "keyword": hit, "field": field})
        for hit in _match_soft_keywords(value, rules.keywords_soft):
            if not _has_match(layers, field, hit, ("L2",)):
                layers.append({"layer": "L2", "keyword": hit, "field": field})
        for hit in match_regex(value, OUTSOURCING_REGEX):
            layers.append({"layer": "L2", "keyword": hit, "field": field})

    # L3 — structural clues (opt-in)
    if rules.detect_structural:
        layers.extend(_match_structural(job))

    has_confirmed = any(m["layer"] in ("L0", "L1") for m in layers)
    level = "confirmed" if has_confirmed else ("suspected" if layers else "clean")

    return {
        "outsourcing_level": level,
        "outsourcing_confirmed": int(level == "confirmed"),
        "outsourcing_matches": json.dumps(layers, ensure_ascii=False) if layers else None,
        "outsourcing_layers": json.dumps(_dedup_layers(layers), ensure_ascii=False) if layers else None,
        "outsourcing_updated_at": updated_at,
        "outsourcing_rules_version": rules_version(rules),
    }


def _has_match(
    layers: list[dict], field: str, keyword: str, layer_ids: tuple[str, ...]
) -> bool:
    """True if a (layer, field, keyword) triple already exists."""
    return any(
        m.get("layer") in layer_ids
        and m.get("field") == field
        and m.get("keyword") == keyword
        for m in layers
    )


# HR denials such as 不是外包 / 非外包、不驻场 / 不涉及劳务派遣 name the hard
# signal only to rule it out. L4 hits are confirmed-level evidence, so
# counting a denial would poison a legitimate employer's record — the exact
# failure the opt-in gate exists to avoid. The coordinated form covers
# lists sharing one negation (非外包/驻场), and the 均/都 form covers
# 外包和驻场均不接受. The (?<!得) guard keeps 不得不驻场 (must station)
# affirmative.
_REPLY_NEGATION_PREFIX = (
    r"(?:并非|不是|不属于|不涉及|不接受|不需要|不用|无需|不会|不能|没有"
    r"|拒绝|谢绝|无|非|(?<!得)不)"
)


def _strip_negated_reply_signals(text: str, keywords) -> str:
    cleaned = [kw.strip() for kw in keywords or () if isinstance(kw, str) and kw.strip()]
    if not cleaned:
        return text
    alternation = "|".join(re.escape(kw) for kw in sorted(cleaned, key=len, reverse=True))
    coordinated = rf"(?:{alternation})(?:\s*[/、和与及]\s*(?:{alternation}))*"
    pattern = re.compile(
        rf"{_REPLY_NEGATION_PREFIX}\s*(?:一家|一间|任何|相关)?\s*{coordinated}"
        # Post-negation needs the quantifier: bare 驻场没有补贴 / 外包不接受
        # 应届生 are affirmative mentions, only 均/都不接受 denies the signal.
        rf"|{coordinated}\s*(?:(?:均|都|一律)\s*(?:不接受|不涉及|不存在|没有)|不存在)",
        re.IGNORECASE,
    )
    return pattern.sub(" ", text)


def classify_reply_text(text: str, rules: Rules) -> list[dict]:
    """L4: scan an HR reply body for outsourcing signals.

    Returns ``[{layer: 'L4', keyword: '...'}]`` ordered by appearance.
    Empty list when ``rules.use_reply_history`` is False (the default —
    L4 is opt-in because a single HR mis-reply can poison a legitimate
    employer's record; the caller wires in the forward-propagation N-gate
    to mitigate).
    """
    if not rules.enabled or not rules.use_reply_history:
        return []
    if not text:
        return []
    cleaned = _strip_negated_reply_signals(str(text), rules.keywords_hard)
    return [
        {"layer": "L4", "keyword": kw, "field": "reply"}
        for kw in _match_hard_keywords(cleaned, rules.keywords_hard)
    ]


def parse_persisted_columns(row: dict) -> dict:
    """Hydrate persisted JSON columns back into dict/list shape.

    Used by the read path so ``JobsTable`` / ``JobDetailModal`` can keep
    consuming a flat dict without parsing JSON themselves. JSON decode
    errors fall back to empty lists so a corrupted row never breaks the
    API.
    """
    matches = _json_list(row.get("outsourcing_matches"))
    layers = _json_list(row.get("outsourcing_layers"))
    keywords = []
    for match in matches:
        keyword = match.get("keyword") if isinstance(match, dict) else match
        if isinstance(keyword, str) and keyword and keyword not in keywords:
            keywords.append(keyword)
    level = row.get("outsourcing_level")
    if level not in ("clean", "suspected", "confirmed"):
        level = "suspected" if keywords else "clean"
    return {
        "outsourcing": level != "clean",
        "outsourcing_confirmed": level == "confirmed",
        "outsourcing_matches": keywords,
        "outsourcing_layers": [layer for layer in layers if isinstance(layer, str)],
        "outsourcing_level": level,
        "outsourcing_updated_at": row.get("outsourcing_updated_at"),
    }


def _json_list(value: object) -> list:
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value) if isinstance(value, str) else None
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []
