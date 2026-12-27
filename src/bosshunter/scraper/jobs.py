"""Backward-compatible, BOSS-only collection facade.

The Web multi-platform queue uses ``CollectionOrchestrator``. This module keeps
the historical ``scrape_jobs`` API while applying PR #66's account guardrails
only to BOSS 直聘.
"""

from __future__ import annotations

import time

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from bosshunter.browser import close_tab, evaluate, navigate, new_tab, scroll, wait_for_load
from bosshunter.cancellation import get_stop_event
from bosshunter.cities import get_city_code
from bosshunter.collection.base import CollectorHooks
from bosshunter.collection.city_yield import normalize_city_policy
from bosshunter.collection.models import JobCandidate, PlatformCollectionRequest
from bosshunter.collection.platforms.boss import BossBrowser, BossCollector, generate_boss_job_id
from bosshunter.db import get_db, insert_job, job_exists, recompute_outsourcing
from bosshunter.job_filters import hr_activity_filter_reason, matching_blocked_company, matching_deal_breaker
from bosshunter.outsourcing import load_rules
from bosshunter.platform_safety import PlatformSafetyStop
from bosshunter.throttle import PageThrottle

console = Console()


def _generate_job_id(url: str) -> str:
    return generate_boss_job_id(url)


def _resolve_city_code(city: str, config: dict) -> str | None:
    search_config = config.get("search", {}) if isinstance(config.get("search"), dict) else {}
    custom_codes = search_config.get("city_codes") if isinstance(search_config.get("city_codes"), dict) else {}
    custom = custom_codes.get(city)
    if custom not in (None, ""):
        return str(custom)
    return get_city_code(city)


def _positive_int(value: object, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return max(int(value), 1)
    except (TypeError, ValueError, OverflowError):
        # int(float("inf")) raises OverflowError; a hand-edited .inf in
        # search.max_pages must fall back to the default, not crash collection.
        return default


def _clean_string_list(value: object) -> list[str]:
    """Normalize a config list field without iterating a scalar string.

    Hand-written YAML commonly writes ``cities: 北京`` or
    ``keywords: Python工程师`` instead of a one-item list. Iterating that
    string would search one character at a time (``北``/``京``, ``P``/``y``…),
    so treat a bare string as the single intended entry. Other non-list
    scalars are not iterable config and yield no entries instead of raising.
    Duplicate entries (a common copy-paste slip in hand-edited config) are
    dropped after stripping, preserving order: a repeated keyword would
    otherwise rebuild the identical city+keyword search combo and re-read
    the same pages against the daily search-page guardrail.
    """
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    cleaned: list[str] = []
    for item in value:
        entry = str(item).strip()
        if entry and entry not in cleaned:
            cleaned.append(entry)
    return cleaned


def _legacy_request(config: dict, keywords: list[str]) -> PlatformCollectionRequest:
    search_config = config.get("search", {}) if isinstance(config.get("search"), dict) else {}
    profile = config.get("profile") if isinstance(config.get("profile"), dict) else {}
    cities = _clean_string_list(search_config.get("cities")) or _clean_string_list(
        profile.get("target_cities", ["北京"])
    )
    custom_codes = search_config.get("city_codes") if isinstance(search_config.get("city_codes"), dict) else {}
    return PlatformCollectionRequest(
        platform="boss",
        keywords=_clean_string_list(keywords),
        cities=cities,
        city_codes={str(city): str(code) for city, code in custom_codes.items()},
        max_pages=min(_positive_int(search_config.get("max_pages", 3), 3), 10),
        sort=str(search_config.get("sort") or "default"),
        filters=search_config.get("filters") if isinstance(search_config.get("filters"), dict) else {},
        city_yield_policy=normalize_city_policy(search_config.get("city_yield_policy")),
    )


def _scrape_jobs_impl(
    config: dict,
    keywords: list[str],
    limit: int | None = None,
    *,
    collected_job_ids: list[str] | None = None,
) -> int:
    """Collect BOSS jobs; Zhilian/51job never enter this facade or its quotas."""
    db = get_db()
    stop_event = get_stop_event(config)
    report_state = {"stop_reason": None, "new_count": 0}
    config["_workbench_collect_report"] = report_state
    if stop_event is not None and stop_event.is_set():
        db.close()
        return 0

    effective_target = None if limit is None else max(int(limit), 0)
    if effective_target == 0:
        db.close()
        return 0

    request = _legacy_request(config, keywords)
    counts = {
        "seen": 0, "new": 0, "duplicate": 0, "filtered": 0,
        "parse_failed": 0, "save_failed": 0, "search_pages": 0,
    }
    progress_callback = config.get("_workbench_collect_progress")
    profile = config.get("profile", {}) if isinstance(config.get("profile"), dict) else {}
    outsourcing_rules = load_rules(config)
    recompute_outsourcing(db, outsourcing_rules)
    receipt = {"sequence": 0, "inserted": False}
    city_context = {}

    def bind_city(city, tracker):
        city_context.update(city=city, tracker=tracker)

    def emit() -> None:
        if callable(progress_callback):
            progress_callback(dict(counts))

    def inspect(candidate: JobCandidate) -> bool:
        counts["seen"] += 1
        if job_exists(db, candidate.storage_id):
            counts["duplicate"] += 1
            emit()
            return False
        if matching_deal_breaker(candidate.title, profile.get("deal_breakers", [])):
            counts["filtered"] += 1
            emit()
            return False
        if matching_blocked_company(candidate.company, profile.get("blocked_companies", [])):
            counts["filtered"] += 1
            emit()
            return False
        emit()
        return True

    def save(candidate: JobCandidate) -> bool:
        receipt.update(sequence=receipt["sequence"] + 1, inserted=False)
        if hr_activity_filter_reason(candidate.hr_active, profile):
            counts["filtered"] += 1
            emit()
            return True
        if matching_deal_breaker(candidate.jd, profile.get("jd_deal_breakers", [])):
            counts["filtered"] += 1
            emit()
            return True
        try:
            inserted = insert_job(db, candidate.as_job_record(), rules=outsourcing_rules)
        except Exception:
            counts["save_failed"] += 1
            emit()
            return True
        if inserted is False:
            counts["duplicate"] += 1
        else:
            receipt.update(inserted=True, job_id=candidate.storage_id, search_city=city_context["city"],
                           event_elapsed_ms=city_context["tracker"].elapsed_ms())
            counts["new"] += 1
            report_state["new_count"] = counts["new"]
            if collected_job_ids is not None:
                collected_job_ids.append(candidate.storage_id)
        emit()
        return bool(
            (stop_event is None or not stop_event.is_set())
            and (effective_target is None or counts["new"] < effective_target)
        )

    def parse_failed(_reason: str) -> None:
        counts["parse_failed"] += 1
        emit()

    def event(**values) -> None:
        if values.get("phase") == "loading_list":
            counts["search_pages"] += 1
        if values.get("increment_filtered") or values.get("message") == "BOSS 列表预筛不通过":
            counts["filtered"] += 1
        emit()

    collector = BossCollector(
        browser=BossBrowser(
            new_tab=new_tab, close_tab=close_tab, evaluate=evaluate,
            navigate=navigate, scroll=scroll, wait_for_load=wait_for_load,
        ),
        throttle_factory=PageThrottle,
        sleep=time.sleep,
        config=config,
        safety_conn=db,
    )
    try:
        result = collector.collect(
            request,
            CollectorHooks(
                stop_event=stop_event,
                on_list_candidate=inspect,
                on_candidate=save,
                on_parse_failed=parse_failed,
                on_event=event,
                last_save_receipt=lambda: receipt,
                on_city_start=bind_city,
                can_checkpoint=lambda: counts["save_failed"] == 0,
            ),
        )
        if result.reason_code:
            report_state["stop_reason"] = result.reason_code
        report_state.update({f"{key}_count": value for key, value in counts.items()})
        emit()
        return counts["new"]
    finally:
        db.close()


def scrape_jobs(
    config: dict,
    keywords: list[str],
    limit: int | None = None,
    *,
    collected_job_ids: list[str] | None = None,
) -> int:
    try:
        from bosshunter.browser.ownership import browser_execution
        with browser_execution():
            return _scrape_jobs_impl(config, keywords, limit, collected_job_ids=collected_job_ids)
    except PlatformSafetyStop as exc:
        report = config.setdefault("_workbench_collect_report", {})
        report["stop_reason"] = exc.reason
        console.print(f"[yellow]BOSS 采集已安全停止：{exc.reason}[/yellow]")
        return int(report.get("new_count") or 0)
