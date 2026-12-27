"""Shared job filtering helpers."""

import re
import unicodedata

CITY_SEPARATOR = "·"


def _escape_like(value: str) -> str:
    """Escape backslashes first so user input cannot become LIKE syntax."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def job_keyword_match_clause(keyword: str) -> tuple[str, list[str]]:
    """Build a literal substring match across the searchable job fields."""
    pattern = f"%{_escape_like(keyword)}%"
    columns = ("title", "company", "jd", "score_reason")
    clause = " OR ".join(f"{column} LIKE ? ESCAPE '\\'" for column in columns)
    return f"({clause})", [pattern] * len(columns)


def city_base_name(city: str) -> str:
    """Return the city part of a platform label such as 上海·浦东新区."""
    return str(city or "").strip().split(CITY_SEPARATOR)[0].strip()


def city_match_clause(cities: list[str]) -> tuple[str, list[str]]:
    """Build a SQL condition matching whole cities, district-suffixed labels included."""
    clauses: list[str] = []
    params: list[str] = []
    for city in cities:
        base = city_base_name(city)
        if not base:
            continue
        escaped = _escape_like(base)
        clauses.append("TRIM(COALESCE(city, '')) = ? OR TRIM(COALESCE(city, '')) LIKE ? ESCAPE '\\'")
        params.extend([base, f"{escaped}{CITY_SEPARATOR}%"])
    if not clauses:
        return "(1 = 0)", []
    return f"({' OR '.join(clauses)})", params


HR_ACTIVITY_FILTERS = {"", "1d", "3d", "7d", "30d", "unknown"}


def validate_hr_activity_config(profile: dict, *, stored: bool = False) -> None:
    days = profile.get("hr_active_max_days", 0)
    if type(days) is not int or days < 0 or (days > 365 and not stored):
        raise ValueError("hr_active_max_days 必须是 0-365 的整数（0 表示不限）")
    if not isinstance(profile.get("hr_active_keep_unknown", True), bool):
        raise ValueError("hr_active_keep_unknown 必须是布尔值")  # noqa: TRY004 - config errors use ValueError


def hr_activity_filter_reason(value: str | None, profile: dict) -> str | None:
    """Return a collection rejection reason; unknown activity is kept by default."""
    validate_hr_activity_config(profile, stored=True)
    limit = profile.get("hr_active_max_days", 0)
    if not limit:
        return None
    days = parse_hr_active_days(value)
    if days is None:
        return None if profile.get("hr_active_keep_unknown", True) else "HR 活跃度未知"
    if days > limit:
        return f"HR 活跃时间不在近 {limit} 天内：{value}"
    return None


def validate_hr_activity_filter(value: str) -> str:
    if value not in HR_ACTIVITY_FILTERS:
        raise ValueError("hr_active_within 参数无效")
    return value


def matches_hr_activity(value: str | None, activity_filter: str) -> bool:
    if not activity_filter:
        return True
    days = parse_hr_active_days(value)
    if activity_filter == "unknown":
        return days is None
    return days is not None and days <= int(activity_filter[:-1])


def _normalized_rules(rules: object) -> list[str]:
    """Normalize hand-edited config rule values into a list of keywords.

    A scalar string is one whole rule (not one rule per character), null
    means no rules, numeric items like YAML ``[996]`` become ``"996"``, and
    other non-string items are skipped instead of crashing the prefilter.
    """
    if rules is None:
        return []
    if isinstance(rules, str) or not isinstance(rules, (list, tuple)):
        rules = [rules]
    normalized = []
    for rule in rules:
        if isinstance(rule, str):
            cleaned = rule.strip()
        elif isinstance(rule, (int, float)) and not isinstance(rule, bool):
            cleaned = str(rule)
        else:
            continue
        if cleaned:
            normalized.append(cleaned)
    return normalized


def matching_deal_breaker(text: str, deal_breakers: list[str]) -> str | None:
    """Return the first deal-breaker keyword found in text."""
    text_lower = text.lower()
    for keyword in _normalized_rules(deal_breakers):
        if keyword.lower() in text_lower:
            return keyword
    return None


_ZERO_WIDTH_RE = re.compile("[\u200b\u200c\u200d\ufeff]")
# 法定组织形式后缀（长者优先）：全称与平台简称的核心名比较时剥离。
_LEGAL_SUFFIXES = (
    "有限责任公司", "股份有限公司", "集团有限公司", "有限公司", "股份公司",
    "分公司", "集团", "公司",
    "incorporated", "corporation", "company", "limited",
    "inc", "corp", "llc", "ltd", "plc", "gmbh", "co",
)
# 尾部括号里的分支机构标注，如「某科技（成都分公司）」归属母公司核心名。
_BRANCH_PAREN_RE = re.compile(r"[(【\[][^)】\]]*(?:分公司|分部|办事处|分行)[)】\]]$")


def _normalized_company_name(value: object) -> str:
    """NFKC 统一全/半角与括号宽度，去掉全部空白与零宽字符后大小写折叠。"""
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"\s+", "", _ZERO_WIDTH_RE.sub("", text))


def _company_core_name(normalized: str) -> str:
    """Strip trailing legal-form/branch suffixes, leaving the core name."""
    core = normalized.rstrip(".,，。;；")
    while core:
        stripped = _BRANCH_PAREN_RE.sub("", core).rstrip(".,，。;；")
        if stripped != core and stripped:
            core = stripped
            continue
        for suffix in _LEGAL_SUFFIXES:
            # 英文后缀要求剩余核心至少 2 字符，避免把 Zinc 剥成 z 之类误判。
            min_core = 2 if suffix.isascii() else 1
            if core.endswith(suffix) and len(core) - len(suffix) >= min_core:
                core = core[: -len(suffix)].rstrip(".,，。;；")
                break
        else:
            return core
    return core


def matching_blocked_company(company: str, blocked_companies: list[str]) -> str | None:
    """Return the first blocked-company rule contained in a company name.

    Matching is done on NFKC/whitespace-normalized names so full-width,
    bracket-width and spacing variants cannot slip past the blacklist.
    A rule written as the full legal name (``某科技有限公司``) also matches
    the short platform name (``某科技``) when their core names — legal-form
    and branch suffixes stripped — are exactly equal; core comparison is
    equality-only, never substring, so similarly named companies are safe.
    """
    company_normalized = _normalized_company_name(company)
    if not company_normalized:
        return None
    company_core = _company_core_name(company_normalized)
    for rule in _normalized_rules(blocked_companies):
        rule_normalized = _normalized_company_name(rule)
        if not rule_normalized:
            continue
        if rule_normalized in company_normalized:
            return rule
        rule_core = _company_core_name(rule_normalized)
        if rule_core and rule_core == company_core and (
            rule_core != rule_normalized or company_core != company_normalized
        ):
            return rule
    return None


_HR_ACTIVE_NOISE = ("来自boss直聘", "boss直聘", "kanzhun", "直聘", "boss", "来自")
_HR_ACTIVE_DURATION_RE = re.compile(
    r"(?:近|最近)?([0-9]{1,4}|[一二两三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])"
    r"(分钟|小时|日|天|周|个?月|年)(?:内|前)?活跃"
)
_CN_DIGITS = {char: value for value, char in enumerate("零一二三四五六七八九")}
_CN_DIGITS["两"] = 2


def _activity_amount(token: str) -> int:
    if token.isdecimal():
        return int(token)
    tens, separator, ones = token.partition("十")
    if not separator:
        return _CN_DIGITS[token]
    return _CN_DIGITS.get(tens, 1) * 10 + _CN_DIGITS.get(ones, 0)


def parse_hr_active_days(value: str | None) -> float | None:
    """Parse BOSS 招聘者活跃度文案为“最多多少天前活跃”，无法识别时返回 None。

    BOSS 详情页会把渠道水印插进文案（如「刚刚kanzhun活跃」「2直聘月内活跃」），
    先剔除这些噪声再匹配。未知活跃度返回 None，由调用方决定是否保留。
    """
    text = str(value or "").strip().lower()
    for noise in _HR_ACTIVE_NOISE:
        text = text.replace(noise, "")
    text = re.sub(r"\s+", "", text)
    if not text or "未活跃" in text or "不活跃" in text or text.startswith("非"):
        return None
    if text in {"在线", "当前在线", "今天活跃"} or "刚刚" in text or "今日" in text:
        return 0
    if text in {"昨日活跃", "昨天活跃"}:
        return 2
    match = _HR_ACTIVE_DURATION_RE.fullmatch(text)
    if match:
        token, unit = match.groups()
        amount = _activity_amount(token)
        if unit in {"分钟", "小时"}:
            return amount / (1440 if unit == "分钟" else 24)
        return amount * {"天": 1, "日": 1, "周": 7, "月": 30, "个月": 30, "年": 365}[unit]
    if "本周" in text:
        return 7
    if "本月" in text:
        return 30
    if "半年前" in text:
        # 半年前 = 超过半年，避免与「近半年活跃」在 180 天阈值上混淆。
        return 181
    if "半年" in text:
        return 180
    return None


def hr_active_limit_days(profile: dict) -> int:
    """Return the configured maximum HR inactivity in days (0 = 不限制)."""
    try:
        value = int(profile.get("hr_active_max_days", 0) or 0)
    except (TypeError, ValueError):
        return 0
    return max(value, 0)


# 日薪/周薪/时薪的时间单位（年薪由 _YEARLY_RE 单独折算为月薪）。
# 覆盖半角/全角斜杠、「每小时」「时薪30元」等常见等价写法；「每月/月薪」不在此列。
_NON_MONTHLY_UNIT_RE = re.compile(
    r"[/／]\s*(?:天|日|周|星期|小时|时)"
    r"|每\s*(?:天|日|周|星期|小时|时)"
    r"|(?:日薪|周薪|时薪)"
    r"|日结"
)
_YEARLY_RE = re.compile(r"[/／]\s*(?:年|12\s*个月)|年薪")
_K_RANGE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*[kK]?\s*[-~～—–−至]\s*(\d+(?:\.\d+)?)\s*[kK](?![A-Za-z0-9_])"
)
_K_SINGLE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[kK](?![A-Za-z0-9_])")
_CN_RANGE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(千|万|[wW](?![A-Za-z0-9_]))?\s*(元)?"
    r"\s*[-~～—–−至]\s*"
    r"(\d+(?:\.\d+)?)\s*(千|万|[wW](?![A-Za-z0-9_]))?\s*(元)?"
)
_CN_SINGLE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:(千|万|[wW](?![A-Za-z0-9_]))\s*元?|元)"
)
# 千分位分隔符（半角/全角逗号）：只去掉严格三位分组的逗号，
# 避免把「15-25K,13薪」之类普通逗号误当数字的一部分。
_THOUSANDS_COMMA_RE = re.compile(r"(?<=\d)[,，](?=\d{3}(?!\d))")


def _cn_amount_to_k(value: str, unit: str | None) -> float:
    amount = float(value)
    if unit in ("万", "w", "W"):
        return amount * 10
    if unit == "千":
        return amount
    return amount / 1000


def _parse_cn_salary_range_k(salary: str) -> tuple[float, float] | None:
    """Parse 元/千/万/W salary ranges used by 智联, 51job, 猎聘, and 鱼泡 into K units."""
    match = _CN_RANGE_RE.search(salary)
    if match:
        raw_low, low_unit, low_yuan, raw_high, high_unit, high_yuan = match.groups()
        if high_unit or high_yuan:
            # 「1-2万」「5-8千元」只在末位带单位，首位沿用末位单位；若首位已带「元」则不继承。
            resolved_low_unit = low_unit or (None if low_yuan else high_unit)
            return _cn_amount_to_k(raw_low, resolved_low_unit), _cn_amount_to_k(raw_high, high_unit)

    single = _CN_SINGLE_RE.search(salary)
    if single:
        raw_value, unit = single.groups()
        value = _cn_amount_to_k(raw_value, unit)
        return value, value

    return None


def parse_monthly_salary_k(salary: str) -> tuple[float, float] | None:
    """Parse monthly (or annualized) salary labels across platforms into K/month."""
    normalized = _THOUSANDS_COMMA_RE.sub("", str(salary or "").strip())
    if not normalized or _NON_MONTHLY_UNIT_RE.search(normalized):
        return None

    range_match = _K_RANGE_RE.search(normalized)
    if range_match:
        low, high = (float(value) for value in range_match.groups())
    else:
        cn_range = _parse_cn_salary_range_k(normalized)
        if cn_range is not None:
            low, high = cn_range
        else:
            single_match = _K_SINGLE_RE.search(normalized)
            if not single_match:
                return None
            low = high = float(single_match.group(1))

    low, high = min(low, high), max(low, high)
    if low <= 0:
        return None
    if _YEARLY_RE.search(normalized):
        low /= 12
        high /= 12
    return low, high
