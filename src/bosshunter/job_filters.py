"""Shared job filtering helpers."""

import re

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


def matching_deal_breaker(text: str, deal_breakers: list[str]) -> str | None:
    """Return the first deal-breaker keyword found in text."""
    text_lower = text.lower()
    for keyword in deal_breakers:
        cleaned_keyword = keyword.strip()
        if cleaned_keyword and cleaned_keyword.lower() in text_lower:
            return keyword
    return None


def matching_blocked_company(company: str, blocked_companies: list[str]) -> str | None:
    """Return the first blocked-company rule contained in a company name."""
    company_lower = str(company or "").strip().lower()
    for rule in blocked_companies or []:
        cleaned_rule = str(rule or "").strip()
        if cleaned_rule and cleaned_rule.lower() in company_lower:
            return cleaned_rule
    return None


_HR_ACTIVE_NOISE = ("来自boss直聘", "boss直聘", "kanzhun", "直聘", "boss", "来自")
# 采集器（collection/platforms/boss.py 的 HR_ACTIVE_PATTERN）产出的文案包括
# 「3天内活跃」「两天内活跃」「3个月内活跃」「十天内活跃」：单位有天/个月，
# 数字可能是中文。解析器必须覆盖同一集合，否则返回 None 会让预筛放行陈旧 HR。
_HR_ACTIVE_UNIT_DAYS = {"日": 1, "天": 1, "周": 7, "个月": 30, "月": 30, "年": 365}
_HR_ACTIVE_PATTERN = re.compile(
    r"([0-9]+|[一二两三四五六七八九十]+)\s*(个月|日|天|周|月|年)内"
)
_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}


def _parse_hr_active_number(raw: str) -> int | None:
    """Parse an Arabic or Chinese numeral as used in HR activity labels."""
    if raw.isdigit():
        return int(raw)
    if "十" in raw:
        tens, _, ones = raw.partition("十")
        if (tens and tens not in _CN_DIGITS) or (ones and ones not in _CN_DIGITS):
            return None
        return _CN_DIGITS.get(tens, 1) * 10 + _CN_DIGITS.get(ones, 0)
    return _CN_DIGITS.get(raw)


def parse_hr_active_days(value: str) -> int | None:
    """Parse BOSS 招聘者活跃度文案为“最多多少天前活跃”，无法识别时返回 None。

    BOSS 详情页会把渠道水印插进文案（如「刚刚kanzhun活跃」「2直聘月内活跃」），
    先剔除这些噪声再匹配。未知活跃度返回 None，由调用方决定是否保留。
    """
    text = str(value or "").strip().lower()
    for noise in _HR_ACTIVE_NOISE:
        text = text.replace(noise, "")
    text = text.replace(" ", "")
    if not text:
        return None
    # 「不在线/未在线」含「在线」子串，否定前缀时不能判 0 天（离线同理走未知）。
    if re.search(r"(?<![不未])在线", text) or "刚刚" in text or "今日" in text:
        return 0
    match = _HR_ACTIVE_PATTERN.search(text)
    if match:
        amount = _parse_hr_active_number(match.group(1))
        if amount is not None:
            return amount * _HR_ACTIVE_UNIT_DAYS[match.group(2)]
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
    r"(\d+(?:\.\d+)?)\s*[kK]?\s*[-~～—至]\s*(\d+(?:\.\d+)?)\s*[kK](?![A-Za-z0-9_])"
)
_K_SINGLE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[kK](?![A-Za-z0-9_])")
_CN_RANGE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(千|万|[wW](?![A-Za-z0-9_]))?\s*(元)?"
    r"\s*[-~～—至]\s*"
    r"(\d+(?:\.\d+)?)\s*(千|万|[wW](?![A-Za-z0-9_]))?\s*(元)?"
)
_CN_SINGLE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:(千|万|[wW](?![A-Za-z0-9_]))\s*元?|元)"
)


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
    normalized = str(salary or "").strip()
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
