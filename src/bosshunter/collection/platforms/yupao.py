"""Read public job pages on 鱼泡直聘 through the existing browser session."""

from __future__ import annotations

import json
import math
import random
import re
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from bosshunter import browser
from bosshunter.ai.prefilter import _contains_internship_signal, salary_filter_result
from bosshunter.collection.base import CollectionError, CollectorHooks
from bosshunter.collection.models import JobCandidate, PlatformCollectionRequest, PlatformCollectionResult
from bosshunter.throttle import SendWindowChecker, should_take_day_off


# Region IDs from the public city links on yupao.com/zhaogong/a25c877/.
YUPAO_CITIES = {
    "全国": "1", "北京": "2", "上海": "25", "天津": "27", "重庆": "32", "厦门": "60",
    "广州": "76", "深圳": "77", "佛山": "80", "郑州": "149", "武汉": "180", "长沙": "197",
    "南京": "220", "苏州": "221", "无锡": "222", "青岛": "284", "西安": "311", "成都": "322",
    "杭州": "383", "宁波": "388", "合肥": "3401",
}
HOST = "www.yupao.com"
JOB_PATH = re.compile(r"/zhaogong/(\d+)(?:/[A-Za-z0-9_-]+)?\.html")


def job_id(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme != "https" or parts.netloc != HOST:
        return ""
    match = JOB_PATH.fullmatch(parts.path)
    return match[1] if match else ""


def search_url(code: str, keyword: str) -> str:
    if code not in YUPAO_CITIES.values():
        raise CollectionError("invalid_search", "鱼泡仅支持已收录城市的公开列表")
    return f"https://www.yupao.com/topic/a{code}c0/?" + urlencode({"keywords": keyword})


# Use visible text and ordinary job links only. In particular, the login/register
# navigation link is shown even to anonymous visitors on usable public pages.
_PAGE = r"""(() => {
    const body = document.body?.innerText || '';
    const read = selector => document.querySelector(selector)?.innerText?.trim() || '';
    return JSON.stringify({
        url: location.href, title: document.title, body,
        heading: read('h1'), company: read('.com-name'),
        links: Array.from(document.querySelectorAll('a[href]'))
            .filter(a => a.getClientRects().length && !a.closest('nav, footer') && a.innerText.trim())
            .map(a => a.href).filter(h => /\/zhaogong\/\d/.test(h))
    });
})()"""
_RISK = re.compile(r"请完成.{0,5}验证|滑动验证|人机验证|访问过于频繁|操作过于频繁|安全验证|访问受限|访问频繁")
_LOGIN = re.compile(r"请先登录|登录后(?:才可|方可|才能|即可)?(?:查看|浏览)(?:职位|岗位|详情)|登录以继续")
_OFFLINE = re.compile(r"该职位已(?:下线|关闭|过期)|职位已(?:下架|失效)|该岗位已停止招聘")
_EMPTY = re.compile(r"暂无(?:相关|符合条件的)?(?:职位|岗位)|没有找到.{0,15}(?:职位|岗位)|未找到.{0,10}(?:职位|岗位)")
_SALARY_NUMBER = r"(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:\.\d+)?"
_SALARY = re.compile(
    r"薪资面议|面议|" + _SALARY_NUMBER + r"[千万kK元]?(?:\s*[-~至]\s*" + _SALARY_NUMBER + r")?"
    r"(?:[千万kK元]+)?\s*[/／]\s*(?:月|天|日|小时|年)(?:[·・]\d+薪)?"
)
_BAD_TEXT = re.compile(r"[\ue000-\uf8ff\ufffd]")


def job_is_offline(body: str) -> bool:
    header = body.partition("职位详情")[0]
    return bool(_OFFLINE.search(body)) or any(line.strip() == "已招满" for line in header.splitlines())


def readable(value: str) -> str:
    value = value.strip()
    return "" if _BAD_TEXT.search(value) else value


def matches_search(requested: str, actual: str, title: str) -> bool:
    expected, current = urlsplit(requested), urlsplit(actual)
    query, observed = parse_qs(expected.query), parse_qs(current.query)
    if expected.scheme != current.scheme or expected.netloc != current.netloc:
        return False
    if expected.path.rstrip("/") == current.path.rstrip("/"):
        return all(observed.get(k) == v for k, v in query.items())
    area = re.fullmatch(r"/topic/a(\d+)c0/", expected.path)
    if area and re.fullmatch(rf"/topic/a{area[1]}-[a-zA-Z0-9_-]+/?", current.path):
        # Regional SEO links carry the area in the path and the keyword in the title.
        term = query["keywords"][0].casefold()
        heading = re.match(r"^「(.+?)招聘信息」", title)
        city = next((name for name, code in YUPAO_CITIES.items() if code == area[1]), "")
        return bool(heading and heading[1].casefold() == ("" if city == "全国" else city) + term)
    return False


def section(body: str, heading: str, end: str) -> str:
    match = re.search(r"(?m)^\s*(?:" + heading + r")[：:]?[ \t]*\n", body)
    if not match:
        return ""
    remainder = body[match.end():]
    return re.split(r"(?m)^\s*(?:" + end + r")[：:]?[ \t]*(?:\n|$)", remainder, maxsplit=1)[0].strip()


_DEGREE = r"(?:博士后|博士|硕士|本科|大专)"
# Degree mentions the JD explicitly rejects must not become the requirement:
# 「大专及以下勿投，需本科」is a 本科 job, 「谢绝博士后，本科即可」likewise.
# 无/非 are deliberately absent: 「无本科勿投」「非本科勿投」require the degree.
_NEGATED_DEGREE = re.compile(
    r"(?<!不)(?:谢绝|拒绝|不招|不接受|不要|不要求|无需|不需要)\s*"
    + _DEGREE + r"(?:\s*[/、和及]\s*" + _DEGREE + r")*"
    + r"|(?<!非)(?<!无)" + _DEGREE
    + r"(?:及以下|以下)?\s*(?:学历)?\s*(?:勿投|请勿投递|不予考虑)"
)


def _education_from_jd(jd: str) -> str:
    match = re.search(r"博士|硕士|本科|大专|学历不限", _NEGATED_DEGREE.sub("", jd[:100]))
    return match[0] if match else ""


def parse_detail(page: dict, city: str, keyword: str, url: str) -> JobCandidate:
    body = page["body"]
    title = readable(page["heading"])
    jd = section(body, "职位详情", "职位总结|工作地址|工商信息|鱼泡安全保障|相同职位推荐")
    jd = re.sub(r"(?m)^\s*(?:微信扫码分享|举报)\s*$", "", jd).strip()
    company = section(body, "公司名称", "法定代表人|成立日期").splitlines()
    company = (company[0] if company else "") or page["company"]
    location = section(body, "工作地址", "搜索|相同职位推荐|鱼泡安全保障").splitlines()
    address = next((line.strip() for line in location if line.strip()), "")
    if not address:
        summary = re.search(r"(?m)^工作地点[：:\s]*([^\n]+)", body)
        address = summary[1].strip() if summary else ""
    header = body.split("职位详情", 1)[0]
    choices = [city] if city != "全国" else YUPAO_CITIES.keys()
    reported_city = next((c for c in choices if c != "全国" and address.startswith(c)), "")
    if not reported_city:
        # Province-prefixed addresses ("广东省深圳市南山区") name the city
        # mid-string; requiring the 市 suffix keeps street/building names
        # that merely contain a city name from counting as that city.
        named = [(address.find(c + "市"), c) for c in choices if c != "全国" and c + "市" in address]
        reported_city = min(named)[1] if named else ""
    # If the city is outside the bundled picker, retain the platform's stated address.
    reported_city = reported_city or address
    salary = next((m[0] for m in _SALARY.finditer(header)), "")
    education = _education_from_jd(jd)
    if not title or not jd.strip():
        raise CollectionError("selector_changed", "职位详情缺少可读的职位名称或岗位描述")
    if not readable(jd) or _BAD_TEXT.search(company):
        raise CollectionError("unreadable_job", "职位详情含有不可读字符，已跳过该岗位")
    return JobCandidate(
        platform="yupao", source_job_id=job_id(url), title=title, company=company.strip(),
        salary=salary, city=reported_city, education=education,
        jd=jd, url=url, source_keyword=keyword,
    )


class _Stopped(Exception):
    pass


class YupaoCollector:
    platform = "yupao"

    def __init__(self, config=None, *, session=browser, delay: float | tuple[float, float] = (10, 18)):
        self.config = config or {}
        self.session = session
        low, high = (delay, delay) if isinstance(delay, (int, float)) else delay
        if not (math.isfinite(low) and math.isfinite(high) and 0 <= low <= high):
            raise ValueError("采集等待区间必须为有限非负数，且最小值不能大于最大值")
        self.delay_range = (low, high)

    def _wait(self, hooks, seconds=None):
        if seconds is None:
            seconds = random.uniform(*self.delay_range)
        if hooks.stop_event is None:
            time.sleep(seconds)
        elif hooks.stop_event.wait(seconds):
            raise _Stopped

    def _read(self, hooks, tab, url, *, detail=False):
        self._wait(hooks)
        if not self.session.navigate(tab, url):
            raise CollectionError("navigation_failed", "无法打开招聘页面")
        self.session.wait_for_load(tab, timeout=15)
        for attempt in range(5):
            raw = self.session.evaluate(tab, _PAGE)
            try:
                page = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                page = None
            if isinstance(page, dict) and isinstance(page.get("url"), str) and page["url"]:
                # A malformed payload (non-string text fields, non-list links)
                # is treated as "page not ready yet": retry, then degrade to
                # selector_changed instead of raising an unclassified error.
                title, body = page.get("title", ""), page.get("body", "")
                links = page.get("links", [])
                if not (isinstance(title, str) and isinstance(body, str)
                        and isinstance(links, list)
                        and all(isinstance(link, str) for link in links)):
                    page = None
                else:
                    page = {**page, "title": title, "body": body, "links": links,
                            "heading": page.get("heading") if isinstance(page.get("heading"), str) else "",
                            "company": page.get("company") if isinstance(page.get("company"), str) else ""}
            else:
                page = None
            if page is not None:
                current = urlsplit(page["url"])
                body = page["body"]
                if _RISK.search(page["title"] + "\n" + body):
                    raise CollectionError("rate_limit", "平台要求验证或限制访问，已停止本渠道")
                if re.search(r"/(?:login|passport)(?:/|$)", current.path) or _LOGIN.search(body):
                    raise CollectionError("login_required", "请先在原平台登录")
                if current.scheme != "https" or current.netloc != HOST:
                    raise CollectionError("unexpected_page", "页面跳转到其他站点")
                if detail:
                    if job_id(page["url"]) != job_id(url):
                        raise CollectionError("detail_redirected", "职位详情跳转到了其他岗位")
                    if job_is_offline(body) or "职位详情" in body:
                        return page
                else:
                    if not matches_search(url, page["url"], page.get("title", "")):
                        raise CollectionError("unexpected_page", "平台未保留请求的搜索条件")
                    if page.get("links") or _EMPTY.search(body):
                        return page
            if attempt < 4:
                self._wait(hooks, 0.75)
        raise CollectionError("selector_changed", "页面未显示可识别的职位信息")

    def collect(self, request: PlatformCollectionRequest, hooks: CollectorHooks) -> PlatformCollectionResult:
        platform = self.platform
        throttle = self.config.get("throttle", {})
        if not SendWindowChecker(throttle.get("send_windows", ["09:00-16:00"])).is_active():
            return PlatformCollectionResult(platform, "completed", "outside_window", "当前不在采集时间窗口")
        if should_take_day_off(throttle.get("day_off_probability", 0.05)):
            return PlatformCollectionResult(platform, "completed", "day_off", "今日按配置休息")
        if hooks.stop_event is not None and hooks.stop_event.is_set():
            return PlatformCollectionResult(platform, "stopped", "user_stopped", "用户已停止")
        tab = self.session.new_tab("about:blank", background=True)
        if not tab:
            raise CollectionError("browser_unavailable", "无法创建采集标签页")
        try:
            for city in request.cities:
                for keyword in request.keywords:
                    self._collect_search(request, hooks, tab, city, keyword)
        except _Stopped:
            return PlatformCollectionResult(platform, "stopped", "user_stopped", "用户已停止")
        finally:
            self.session.close_tab(tab)
        return PlatformCollectionResult(platform, "completed", "search_exhausted", "已读取请求范围内的公开职位")

    def _collect_search(self, request, hooks, tab, city, keyword):
        city_name = city.removesuffix("市")
        code = request.city_codes[city]
        profile = self.config.get("profile", {})
        hooks.on_event(phase="searching", city=city, keyword=keyword, page=1, max_pages=1)
        url = search_url(code, keyword)
        listing = self._read(hooks, tab, url)
        if _EMPTY.search(listing["body"]):
            return
        links = {}
        for link in listing["links"]:
            if source_id := job_id(link):
                links.setdefault(source_id, link)
        if not links:
            raise CollectionError("selector_changed", "列表未包含原平台职位链接")
        readable_details = 0
        detail_failures: list[CollectionError] = []
        for link in links.values():
            try:
                detail = self._read(hooks, tab, link, detail=True)
                if job_is_offline(detail["body"]):
                    readable_details += 1
                    hooks.on_parse_failed("职位已下线")
                    continue
                candidate = parse_detail(detail, city_name, keyword, link)
            except CollectionError as exc:
                # One stale/redirected/unreadable detail must not abort the
                # remaining links, cities, and keywords (other collectors
                # skip single detail failures the same way). Risk, login,
                # host-jump, and navigation failures still stop the run.
                if exc.code not in {"detail_redirected", "selector_changed", "unreadable_job"}:
                    raise
                detail_failures.append(exc)
                hooks.on_parse_failed(exc.message)
                continue
            readable_details += 1
            candidate.city_code = code
            if not hooks.on_list_candidate(candidate):
                continue
            reason = ""
            if city_name != "全国" and not candidate.city.startswith(city_name):
                reason = "职位地点与搜索城市不符或无法核实"
            elif not profile.get("allow_internship") and _contains_internship_signal({"title": candidate.title}):
                reason = "当前设置不接受实习/管培岗位"
            else:
                score, message = salary_filter_result(candidate.salary, profile)
                if not score:
                    reason = message
            if reason:
                hooks.on_event(increment_filtered=True, filtered_candidate=candidate, message=reason)
            elif not hooks.on_candidate(candidate):
                raise _Stopped
            if not hooks.can_checkpoint():
                raise CollectionError("save_failed", "岗位保存失败")
        if detail_failures and not readable_details:
            # Every detail failed the same way: that is a page-structure
            # change, not stale jobs, so surface it instead of reporting a
            # clean exhausted search.
            raise detail_failures[0]
