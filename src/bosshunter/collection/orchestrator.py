"""Shared filtering, atomic persistence and strictly serial collection queue."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from threading import Event
from typing import Any, Callable
from uuid import uuid4

from bosshunter.cities import get_city_map, valid_boss_city_code
from bosshunter.collection.base import CollectionError, CollectorHooks
from bosshunter.collection.capabilities import PLATFORM_LABELS
from bosshunter.collection.platforms.yupao import YUPAO_CITIES, YupaoCollector
from bosshunter.collection.city_yield import normalize_city_policy
from bosshunter.collection.models import (
    CollectionProgress,
    JobCandidate,
    PlatformCollectionRequest,
    PlatformCollectionResult,
)
from bosshunter.collection.platforms.boss import BossCollector, normalize_boss_search_filters
from bosshunter.collection.platforms.job51 import Job51Collector, get_51job_city_code
from bosshunter.collection.platforms.liepin import LiepinCollector, get_liepin_city_code
from bosshunter.collection.platforms.shixiseng_browser import BrowserShixisengCollector
from bosshunter.collection.platforms.zhilian import ZhilianCollector, get_zhilian_city_code
from bosshunter.collection.registry import CollectorRegistry
from bosshunter.collection_run_store import (
    boss_combo_key, boss_resume_options, claim_boss_resume, create_collection_run,
    save_boss_checkpoint, save_city_state, append_run_job, update_collection_run,
)
from bosshunter.db import (
    fill_shixiseng_job_details,
    get_db,
    insert_job_if_new,
    job_identity_exists,
    recompute_outsourcing,
    shixiseng_detail_updates,
)
from bosshunter.employment import internship_config_error
from bosshunter.job_filters import (
    hr_activity_filter_reason,
    matching_blocked_company,
    matching_deal_breaker,
)
from bosshunter.outsourcing import load_rules


SUPPORTED_PLATFORMS = set(PLATFORM_LABELS)
SORT_OPTIONS = {
    "boss": {"default", "newest"},
    "zhilian": {"default", "newest"},
    "51job": {"default"},
    "liepin": {"default", "newest"},
    "yupao": {"default"},
    "shixiseng": {"default"},
}


def _scalar_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value == value and value not in (float("inf"), float("-inf")):
        return str(value)
    return ""


def _clean_strings(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    result: list[str] = []
    for value in values:
        cleaned = _scalar_text(value)
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def normalize_collection_options(config: dict[str, Any], raw_options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a validated collection request while keeping legacy BOSS config compatible."""
    supplied = deepcopy(raw_options) if isinstance(raw_options, dict) else {}
    raw_platforms = supplied.get("platforms") if isinstance(supplied.get("platforms"), dict) else {}
    configured_platforms = config.get("platforms") if isinstance(config.get("platforms"), dict) else {}
    legacy_search = config.get("search") if isinstance(config.get("search"), dict) else {}
    boss_search = configured_platforms.get("boss", {}).get("search", {}) if isinstance(configured_platforms.get("boss"), dict) else {}
    if not boss_search:
        boss_search = legacy_search
    elif isinstance(legacy_search, dict):
        # ``load_config`` supplies platform defaults even for old config.yaml
        # files. Non-empty legacy search values must still win over those empty
        # defaults, while explicit platform values remain authoritative.
        boss_search = dict(boss_search)
        for key, value in legacy_search.items():
            if value not in (None, "", [], {}):
                if boss_search.get(key) in (None, "", [], {}):
                    boss_search[key] = value
    if (
        isinstance(legacy_search, dict)
        and not raw_platforms.get("boss")
        and not (boss_search.get("keywords") or boss_search.get("cities"))
        and (legacy_search.get("keywords") or legacy_search.get("cities"))
    ):
        boss_search = dict(legacy_search)
    platforms: dict[str, Any] = {}
    for platform in PLATFORM_LABELS:
        settings = configured_platforms.get(platform)
        fallback = settings.get("search", {}) if isinstance(settings, dict) else {}
        if platform == "boss":
            fallback = boss_search
        value = raw_platforms.get(platform) if isinstance(raw_platforms.get(platform), dict) else {}
        search = value.get("search") if isinstance(value.get("search"), dict) else value
        if not isinstance(search, dict):
            search = {}
        base = dict(fallback) if isinstance(fallback, dict) else {}
        base.update(search)
        if platform == "boss" and not base.get("cities"):
            base["cities"] = config.get("profile", {}).get("target_cities", ["北京"])
        platforms[platform] = {
            "keywords": _clean_strings(base.get("keywords")),
            "cities": _clean_strings(base.get("cities")),
            "city_codes": {
                _scalar_text(key): _scalar_text(value)
                for key, value in (base.get("city_codes") or {}).items()
                if _scalar_text(key) and _scalar_text(value)
            } if isinstance(base.get("city_codes"), dict) else {},
            "max_pages": base.get("max_pages", 3 if platform == "boss" else 1),
            "sort": str(base.get("sort") or ("newest" if platform == "boss" else "default")),
            "filters": normalize_boss_search_filters(base.get("filters")) if platform == "boss" else {},
        }
        if platform == "boss":
            platforms[platform]["city_yield_policy"] = normalize_city_policy(base.get("city_yield_policy"))
            platforms[platform]["keyword_start"] = base.get("keyword_start", {})
        elif "city_yield_policy" in search:
            raise ValueError("城市产出策略仅支持 BOSS")

    order = supplied.get("platform_order")
    if order is None:
        configured_order = config.get("collection", {}).get("default_order") if isinstance(config.get("collection"), dict) else None
        order = configured_order if isinstance(configured_order, list) else ["boss"]
        if not supplied:
            enabled_platforms = {"boss"}
            for platform, value in configured_platforms.items():
                if isinstance(value, dict) and value.get("enabled"):
                    enabled_platforms.add(str(platform))
            order = [platform for platform in order if platform in enabled_platforms]
            if not order:
                order = ["boss"]
    order = [str(value).strip() for value in order if str(value).strip()] if isinstance(order, list) else []
    selected_platforms = supplied.get("platforms") if isinstance(supplied.get("platforms"), dict) else None
    if supplied and selected_platforms is not None:
        selected = {str(key).strip() for key in selected_platforms if str(key).strip()}
        order = [platform for platform in order if platform in selected]
    options = {
        "platform_order": order,
        "auto_score": supplied.get("auto_score", False) is True,
        "platforms": {platform: platforms[platform] for platform in order if platform in platforms},
    }
    if supplied.get("resume_run_id"):
        options["resume_run_id"] = supplied["resume_run_id"]
    if "continuous_collection" in supplied:
        options["continuous_collection"] = supplied["continuous_collection"]
    normalized = validate_collection_options(options)
    if "shixiseng" in normalized["platform_order"] and config.get("profile", {}).get("allow_internship") is not True:
        raise ValueError("采集实习僧岗位前，请在个人配置中开启‘接受实习/管培岗位’。")
    if "boss" in normalized["platform_order"]:
        effective = {"profile": config.get("profile", {}), "platforms": {
            "boss": {"search": {"filters": normalized["platforms"]["boss"]["filters"]}},
        }}
        if conflict := internship_config_error(effective):
            raise ValueError(conflict)
    return normalized


def validate_collection_options(options: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(options, dict):
        raise ValueError("采集参数必须是对象")
    order = options.get("platform_order")
    platforms = options.get("platforms")
    if not isinstance(order, list) or not order:
        raise ValueError("至少选择一个采集平台")
    order = [str(value).strip() for value in order]
    if len(order) != len(set(order)):
        raise ValueError("采集平台顺序不能重复")
    if any(platform not in SUPPORTED_PLATFORMS for platform in order):
        raise ValueError("采集平台只支持 " + "、".join(PLATFORM_LABELS))
    if not isinstance(platforms, dict) or set(platforms) != set(order):
        raise ValueError("平台顺序与平台配置不一致")
    if not isinstance(options.get("auto_score", False), bool):
        raise ValueError("auto_score 必须是布尔值")
    normalized: dict[str, Any] = {"platform_order": order, "auto_score": bool(options.get("auto_score")), "platforms": {}}
    if "continuous_collection" in options:
        from bosshunter.collection.session import normalize_session_options
        normalized["continuous_collection"] = normalize_session_options(options["continuous_collection"])
        if normalized["continuous_collection"]["enabled"] and order != ["boss"]:
            raise ValueError("持续采集只支持单独 BOSS 采集")
    if options.get("resume_run_id"):
        if not isinstance(options["resume_run_id"], str) or order != ["boss"]:
            raise ValueError("继续采集必须选择原来的 BOSS 任务")
        normalized["resume_run_id"] = options["resume_run_id"]
    for platform in order:
        value = platforms.get(platform)
        if not isinstance(value, dict):
            raise ValueError(f"{platform} 平台配置无效")
        keywords = _clean_strings(value.get("keywords"))
        cities = _clean_strings(value.get("cities"))
        if not keywords:
            raise ValueError(f"{platform} 至少需要一个非空关键词")
        if not cities:
            raise ValueError(f"{platform} 至少需要一个城市")
        city_codes = value.get("city_codes") if isinstance(value.get("city_codes"), dict) else {}
        city_codes = {_scalar_text(key): _scalar_text(code) for key, code in city_codes.items() if _scalar_text(key)}
        if platform == "yupao":
            city_codes = {}
            for city in cities:
                code = YUPAO_CITIES.get(city) or YUPAO_CITIES.get(city.removesuffix("市"))
                if not code:
                    raise ValueError(f"{PLATFORM_LABELS[platform]}未收录城市：{city}")
                city_codes[city] = code
        if platform == "zhilian":
            for city in cities:
                resolved = get_zhilian_city_code(city)
                if resolved:
                    # The platform snapshot is authoritative for known cities;
                    # this prevents a legacy BOSS code from crossing platforms.
                    city_codes[city] = resolved
            missing_cities = [city for city in cities if not city_codes.get(city)]
            if missing_cities:
                names = "、".join(missing_cities)
                raise ValueError(f"智联暂未内置城市编码：{names}；请换用采集窗口提供的城市名称，不能填写 BOSS 编码")
        if platform == "51job":
            unsupported_cities: list[str] = []
            for city in cities:
                resolved = get_51job_city_code(city)
                if resolved:
                    city_codes[city] = resolved
                else:
                    unsupported_cities.append(city)
            if unsupported_cities:
                names = "、".join(unsupported_cities)
                raise ValueError(f"51job 当前只开放已验证城市：{names} 尚未支持；不会猜测城市编码")
        if platform == "liepin":
            unsupported_cities = []
            for city in cities:
                resolved = get_liepin_city_code(city)
                if resolved:
                    city_codes[city] = resolved
                else:
                    unsupported_cities.append(city)
            if unsupported_cities:
                names = "、".join(unsupported_cities)
                raise ValueError(f"猎聘当前只开放已验证城市：{names} 尚未支持；不会猜测城市编码")
        raw_max_pages = value.get("max_pages", 1 if platform == "yupao" else 3)
        try:
            if isinstance(raw_max_pages, bool):
                raise ValueError("boolean is not a page count")
            max_pages = int(raw_max_pages)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{platform} 最大页数必须是整数") from exc
        if not 1 <= max_pages <= 10:
            raise ValueError(f"{platform} 最大页数范围为 1-10")
        if platform == "yupao" and max_pages != 1:
            raise ValueError("鱼泡直聘每个城市、关键词仅支持公开首屏，请将最大页数设为 1")
        sort = str(value.get("sort") or "default").strip()
        if sort not in SORT_OPTIONS[platform]:
            raise ValueError(f"{platform} 排序方式无效")
        normalized["platforms"][platform] = {
            "keywords": keywords,
            "cities": cities,
            "city_codes": city_codes,
            "max_pages": max_pages,
            "sort": sort,
            "filters": normalize_boss_search_filters(value.get("filters")) if platform == "boss" else {},
        }
        if platform == "boss":
            catalog = get_city_map()
            resolved = [
                (city, valid_boss_city_code(city_codes.get(city))
                 or catalog.get(city) or catalog.get(city.removesuffix("市")) or "")
                for city in cities
            ]
            if not any(code for _, code in resolved):
                raise ValueError(f"BOSS 没有可采集的有效城市：{'、'.join(cities)}；请填写具体城市或提供已确认的 BOSS 地区编码")
            seen_codes = set()
            unique_cities = []
            for city, code in resolved:
                if not code or code not in seen_codes:
                    unique_cities.append(city)
                    if code:
                        seen_codes.add(code)
            normalized["platforms"][platform].update(
                cities=unique_cities, city_codes={city: code for city, code in resolved if code},
                city_yield_policy=normalize_city_policy(value.get("city_yield_policy")),
                keyword_start=value.get("keyword_start", {}),
            )
            cursor = value.get("keyword_start", {})
            if not isinstance(cursor, dict) or any(type(v) is not int or not 0 <= v < len(keywords) for v in cursor.values()):
                raise ValueError("关键词游标无效")
        elif "city_yield_policy" in value:
            raise ValueError("城市产出策略仅支持 BOSS")
    return normalized


class _SharedProcessor:
    def __init__(
        self,
        conn,
        request: PlatformCollectionRequest,
        *,
        run_id: str,
        platform_index: int,
        platform_total: int,
        stop_event: Event | None,
        config: dict[str, Any],
        emit: Callable[[CollectionProgress], None],
    ):
        self.conn = conn
        self.request = request
        self.run_id = run_id
        self.platform_index = platform_index
        self.platform_total = platform_total
        self.stop_event = stop_event
        self.config = config
        self.emit = emit
        self.outsourcing_rules = load_rules(config)
        recompute_outsourcing(conn, self.outsourcing_rules)
        self.progress = CollectionProgress(
            run_id=run_id, platform=request.platform, platform_index=platform_index,
            platform_total=platform_total, phase="queued", target=None,
            max_pages=request.max_pages,
        )
        self.new_job_ids: list[str] = []
        self.filter_records: list[dict[str, str]] = []
        self.error_records: list[dict[str, Any]] = []
        self.city_context = None
        self.last_receipt = {"sequence": 0, "inserted": False}
        self.shixiseng_details: tuple[str, Any, dict[str, Any]] = ("", None, {})

    def bind_city(self, city, tracker) -> None:
        self.city_context = (city, tracker)

    def event(self, *, phase: str | None = None, **values: Any) -> None:
        if phase:
            self.progress.phase = phase
        candidate = values.pop("filtered_candidate", None)
        if values.pop("increment_filtered", False):
            self.progress.filtered += 1
            if isinstance(candidate, JobCandidate):
                self.filter_records.append({
                    "title": candidate.title[:300], "company": candidate.company[:300],
                    "source_job_id": candidate.source_job_id[:200],
                    "reason": str(values.get("message") or "命中过滤规则")[:500],
                })
                self.filter_records = self.filter_records[-200:]
        for key, value in values.items():
            if hasattr(self.progress, key):
                setattr(self.progress, key, value)
        self.emit(self.progress)

    def record_failure(self, kind: str, reason: str, candidate: JobCandidate | None = None) -> None:
        self.error_records.append({
            "kind": kind, "reason": reason[:500],
            "title": candidate.title[:300] if candidate else "",
            "company": candidate.company[:300] if candidate else "",
            "city": self.progress.city, "keyword": self.progress.keyword,
            "page": self.progress.page,
        })
        self.error_records = self.error_records[-200:]

    def inspect(self, candidate: JobCandidate) -> bool:
        self.progress.seen += 1
        exists = job_identity_exists(
            self.conn,
            candidate.platform,
            candidate.source_job_id,
            legacy_job_id=candidate.storage_id,
        )
        row, updates = None, {}
        if exists and candidate.platform == "shixiseng":
            row, updates = shixiseng_detail_updates(self.conn, candidate.as_job_record())
        # save() reuses this result for the same job instead of querying again.
        self.shixiseng_details = (candidate.storage_id, row, updates)
        if exists and not updates:
            self.progress.duplicate += 1
            self.event()
            return False
        profile = self.config.get("profile", {}) if isinstance(self.config.get("profile"), dict) else {}
        if matched := matching_deal_breaker(candidate.title, profile.get("deal_breakers") or []):
            self.event(message=f"职位名命中排除词：{matched}", increment_filtered=True, filtered_candidate=candidate)
            return False
        if matched := matching_blocked_company(candidate.company, profile.get("blocked_companies") or []):
            self.event(message=f"公司命中屏蔽规则：{matched}", increment_filtered=True, filtered_candidate=candidate)
            return False
        self.event()
        return True

    def save(self, candidate: JobCandidate) -> bool:
        self.last_receipt = {"sequence": self.last_receipt["sequence"] + 1, "inserted": False}
        profile = self.config.get("profile", {}) if isinstance(self.config.get("profile"), dict) else {}
        reason = hr_activity_filter_reason(candidate.hr_active, profile) if candidate.platform == "boss" else None
        if reason:
            self.event(message=reason, increment_filtered=True, filtered_candidate=candidate)
            return True
        if matched := matching_deal_breaker(candidate.jd, profile.get("jd_deal_breakers") or []):
            self.event(message=f"JD 命中排除词：{matched}", increment_filtered=True, filtered_candidate=candidate)
            return True
        updated = False
        try:
            if self.city_context:
                city, tracker = self.city_context
                with self.conn:
                    inserted = insert_job_if_new(
                        self.conn, candidate.as_job_record(), rules=self.outsourcing_rules, commit=False,
                    )
                    if inserted:
                        elapsed = tracker.elapsed_ms()
                        state = tracker.with_insert(candidate.storage_id, elapsed)
                        append_run_job(self.conn, self.run_id, candidate.storage_id)
                        save_city_state(self.conn, self.run_id, city, state, commit=False)
                self.last_receipt.update(inserted=inserted, job_id=candidate.storage_id,
                                         event_elapsed_ms=elapsed if inserted else 0, search_city=city)
                if inserted:
                    tracker.record_inserted(candidate.storage_id, elapsed)
                    self.last_receipt["recorded"] = True
            elif candidate.platform == "shixiseng":
                job = candidate.as_job_record()
                with self.conn:
                    inserted = insert_job_if_new(self.conn, job, rules=self.outsourcing_rules, commit=False)
                    inspected_id, row, updates = self.shixiseng_details
                    if not inserted and inspected_id == candidate.storage_id:
                        updated = fill_shixiseng_job_details(self.conn, row, updates, rules=self.outsourcing_rules)
                self.last_receipt.update(inserted=inserted, updated=updated, job_id=candidate.storage_id)
            else:
                inserted = insert_job_if_new(self.conn, candidate.as_job_record(), rules=self.outsourcing_rules)
                self.last_receipt.update(inserted=inserted, job_id=candidate.storage_id)
        except Exception as exc:
            self.progress.save_failed += 1
            reason = f"保存岗位失败：{type(exc).__name__}"
            self.record_failure("save", reason, candidate)
            self.event(message=reason)
            if self.city_context:
                raise CollectionError("persistence_error", "岗位或城市账本保存失败，采集已停止") from exc
            return True
        if inserted:
            self.new_job_ids.append(candidate.storage_id)
        elif not updated:
            self.progress.duplicate += 1
        self.event(phase="saving")
        if self.stop_event is not None and self.stop_event.is_set():
            return False
        return self.stop_event is None or not self.stop_event.is_set()


class CollectionOrchestrator:
    """Run selected platform collectors one after another in the given order."""

    def __init__(
        self,
        config: dict[str, Any],
        *,
        db_path: Path | None = None,
        registry: CollectorRegistry | None = None,
        run_id: str | None = None,
        task_id: str = "",
    ):
        self.config = config
        self.db_path = db_path or Path("./data/bosshunter.db")
        self._uses_default_registry = registry is None
        self.registry = registry or CollectorRegistry({
            "boss": BossCollector,
            "zhilian": ZhilianCollector,
            "51job": Job51Collector,
            "liepin": LiepinCollector,
            "yupao": lambda: YupaoCollector(config),
        })
        self.run_id = run_id or str(uuid4())
        self.task_id = task_id
        self.stop_event = config.get("_workbench_stop_event")

    def run(self, raw_options: dict[str, Any] | None = None) -> dict[str, Any]:
        resume_id = raw_options.get("resume_run_id") if isinstance(raw_options, dict) else None
        if resume_id:
            # The stored search is authoritative, including filters and page limits.
            raw_options = boss_resume_options(self.db_path, str(resume_id), session_id=self.config.get("_collection_session_id"))
        options = normalize_collection_options(self.config, raw_options)
        order = options["platform_order"]
        states: dict[str, dict[str, Any]] = {
            platform: {"status": "queued", "new": 0, "target": None, "percent": None}
            for platform in order
        }
        previous = None
        if resume_id:
            self.run_id = str(resume_id)
            previous = claim_boss_resume(self.db_path, self.run_id, self.task_id, session_id=self.config.get("_collection_session_id"))
            states = deepcopy(previous["platform_states"])
            states.setdefault("boss", {}).update(status="queued", reason_code="", message="继续原任务")
        else:
            create_collection_run(
                self.db_path, run_id=self.run_id, task_id=self.task_id, options=options,
                platform_states=states, enable_boss_resume=order == ["boss"],
                session_id=self.config.get("_collection_session_id"),
                session_round=self.config.get("_collection_session_round"),
            )
        checkpoint_pages = dict(previous["boss_checkpoint"]["pages"]) if previous else {}
        city_states = deepcopy(previous["boss_checkpoint"].get("cities", {})) if previous else {}
        # Cumulative IDs (including a resumed run's earlier segment) are only
        # for persistence/return; round_new_ids tracks this invocation alone
        # so a zero-yield resume is not masked by earlier collections.
        all_new_ids: list[str] = list(previous["collected_job_ids"]) if previous else []
        round_new_ids: list[str] = []
        platform_results: list[PlatformCollectionResult] = []
        conn = get_db(self.db_path)

        def checkpoint(city: str, keyword: str, page: int) -> None:
            checkpoint_pages[boss_combo_key(city, keyword)] = page
            save_boss_checkpoint(conn, self.run_id, checkpoint_pages)

        def city_checkpoint(city: str, state: dict) -> None:
            save_city_state(conn, self.run_id, city, state)
            city_states[city] = state

        try:
            for index, platform in enumerate(order, start=1):
                if self.stop_event is not None and self.stop_event.is_set():
                    states[platform]["status"] = "stopped"
                    states[platform]["reason_code"] = "user_stopped"
                    break
                raw = options["platforms"][platform]
                if platform == "boss":
                    unresolved = [city for city in raw["cities"] if not raw["city_codes"].get(city)]
                    log = self.config.get("_workbench_log")
                    if unresolved and callable(log):
                        log(f"跳过未识别的 BOSS 地区：{'、'.join(unresolved)}；继续采集其他有效城市，原配置保留")
                request = PlatformCollectionRequest(platform=platform, **raw)
                states[platform]["status"] = "running"
                self._persist(states, all_new_ids, platform, status="running")
                processor = _SharedProcessor(
                    conn, request, run_id=self.run_id, platform_index=index, platform_total=len(order),
                    stop_event=self.stop_event, config=self.config,
                    emit=lambda progress, p=platform, processor_ref=None: self._emit(
                        states, p, progress, all_new_ids, processor_ref.new_job_ids if processor_ref else []
                    ),
                )
                if previous:
                    # Do not seed processor.new_job_ids with prior IDs: it is
                    # this segment's new count for shortage/message reporting.
                    processor.filter_records = list(previous["platform_states"].get(platform, {}).get("filter_records") or [])[-200:]
                    processor.error_records = list(previous["platform_states"].get(platform, {}).get("error_records") or [])[-200:]
                    for name in ("seen", "duplicate", "filtered", "parse_failed", "save_failed"):
                        setattr(processor.progress, name, int(previous["platform_states"].get(platform, {}).get(name) or 0))
                prior_save_failures = processor.progress.save_failed
                # Bind the processor into the callback after construction so the
                # current platform's progress is not confused with prior IDs.
                def emit(progress, p=platform, processor_ref=processor):
                    states[p]["filter_records"] = list(processor_ref.filter_records)
                    states[p]["error_records"] = list(processor_ref.error_records)
                    self._emit(states, p, progress, all_new_ids, processor_ref.new_job_ids)
                processor.emit = emit
                hooks = CollectorHooks(
                    stop_event=self.stop_event,
                    on_list_candidate=processor.inspect,
                    on_candidate=processor.save,
                    on_parse_failed=lambda reason, p=processor: self._parse_failed(p, reason),
                    on_event=lambda p=processor, **kwargs: p.event(**kwargs),
                    can_checkpoint=lambda p=processor, baseline=prior_save_failures: p.progress.save_failed == baseline,
                    completed_page=(lambda city, keyword: checkpoint_pages.get(boss_combo_key(city, keyword), 0)),
                    on_page_complete=checkpoint if order == ["boss"] else lambda *_: None,
                    last_save_receipt=lambda p=processor: p.last_receipt,
                    on_city_start=processor.bind_city,
                    city_state=lambda city: city_states.get(city, {}),
                    on_city_state=city_checkpoint,
                )
                try:
                    collector = (
                        BossCollector(config=self.config, safety_conn=conn)
                        if platform == "boss" and self._uses_default_registry
                        else Job51Collector(config=self.config, safety_conn=conn)
                        if platform == "51job" and self._uses_default_registry
                        else ZhilianCollector(config=self.config, safety_conn=conn)
                        if platform == "zhilian" and self._uses_default_registry
                        else LiepinCollector(config=self.config, safety_conn=conn)
                        if platform == "liepin" and self._uses_default_registry
                        else BrowserShixisengCollector(self.config, conn)
                        if platform == "shixiseng" and self._uses_default_registry
                        else self.registry.get(platform)
                    )
                    result = collector.collect(request, hooks)
                except CollectionError as exc:
                    result = PlatformCollectionResult(platform, "blocked", exc.code, exc.message, error=str(exc))
                except Exception as exc:
                    result = PlatformCollectionResult(platform, "failed", "collection_error", f"{platform} 采集失败", error=str(exc)[:500])
                result.new_job_ids = list(processor.new_job_ids)
                processor.progress.new = len(result.new_job_ids)
                result.counts = self._counts(processor.progress)
                if platform == "boss" and result.status in {"completed", "completed_with_shortage"}:
                    if result.status == "completed" and not result.new_job_ids:
                        result.status = "completed_with_shortage"
                        result.reason_code = "no_new_jobs"
                    result.message += (
                        f"；本轮新增 {len(result.new_job_ids)} 条，读取 {processor.progress.seen} 条，"
                        f"重复 {processor.progress.duplicate} 条，过滤 {processor.progress.filtered} 条，"
                        f"解析失败 {processor.progress.parse_failed} 条，保存失败 {processor.progress.save_failed} 条"
                    )
                platform_results.append(result)
                states[platform].update({
                    "status": result.status,
                    "new": len(result.new_job_ids),
                    "percent": processor.progress.percent,
                    "seen": processor.progress.seen,
                    "duplicate": processor.progress.duplicate,
                    "filtered": processor.progress.filtered,
                    "parse_failed": processor.progress.parse_failed,
                    "save_failed": processor.progress.save_failed,
                    "keyword": processor.progress.keyword,
                    "city": processor.progress.city,
                    "page": processor.progress.page,
                    "max_pages": processor.progress.max_pages,
                    "reason_code": result.reason_code,
                    "message": result.message,
                    "city_results": result.city_results,
                })
                all_new_ids.extend(result.new_job_ids)
                round_new_ids.extend(result.new_job_ids)
                self._persist(states, all_new_ids, platform, stop_reason=result.reason_code, error=result.error)
                # A login wall belongs to the current recruitment platform:
                # keep its blocked result but let independent later platforms
                # continue. Other unknown/risk blocks remain queue-wide until
                # they have an equally explicit platform-local classification.
                if (
                    (result.status == "blocked" and result.reason_code != "login_required")
                    or result.reason_code in {"user_stopped", "browser_disconnected", "timing_gap", "persistence_error"}
                    or (self.stop_event and self.stop_event.is_set())
                ):
                    break

        finally:
            conn.close()

        unique_new_ids = list(dict.fromkeys(str(job_id) for job_id in all_new_ids if str(job_id)))
        stop_requested = bool(self.stop_event and self.stop_event.is_set())
        stopped = stop_requested or any(r.status == "stopped" or r.reason_code == "user_stopped" for r in platform_results)
        errors = any(r.status in {"blocked", "failed"} for r in platform_results)
        shortages = any(r.status == "completed_with_shortage" for r in platform_results)
        outcome = "stopped" if stopped else "completed_with_errors" if errors else "completed_with_shortage" if shortages else "completed"
        if options["auto_score"] and unique_new_ids and not stopped and not errors and not any(r.reason_code == "timing_gap" for r in platform_results):
            try:
                self._emit_scoring(states, unique_new_ids)
                from bosshunter.ai.scorer import score_jobs

                score_config = dict(self.config)
                score_config["_workbench_stop_event"] = self.stop_event
                score_jobs(score_config, scope="selected", job_ids=unique_new_ids, limit=None, force_rescore=False)
            except Exception as exc:
                outcome = "completed_with_errors"
                self._persist(states, unique_new_ids, "", error=f"自动评分失败：{str(exc)[:500]}")
        self._persist(states, unique_new_ids, "", status=outcome, stop_reason=getattr(self.stop_event, "reason", "user_stopped") if stop_requested else next((r.reason_code for r in reversed(platform_results) if r.reason_code), ""))
        return {
            "run_id": self.run_id,
            "status": outcome,
            "platforms": states,
            "collected_job_ids": unique_new_ids,
            "round_new_job_ids": list(dict.fromkeys(str(job_id) for job_id in round_new_ids if str(job_id))),
            "results": [result.__dict__ for result in platform_results],
        }

    @staticmethod
    def _counts(progress: CollectionProgress) -> dict[str, int]:
        return {
            "seen": progress.seen, "new": progress.new, "duplicate": progress.duplicate,
            "filtered": progress.filtered, "parse_failed": progress.parse_failed, "save_failed": progress.save_failed,
        }

    def _parse_failed(self, processor: _SharedProcessor, reason: str) -> None:
        processor.progress.parse_failed += 1
        processor.record_failure("parse", reason)
        processor.event(phase="loading_detail", message=reason)

    def _emit(
        self,
        states: dict[str, dict[str, Any]],
        platform: str,
        progress: CollectionProgress,
        all_new_ids: list[str],
        platform_new_ids: list[str],
    ) -> None:
        progress.new = len(platform_new_ids) if progress.platform == platform else progress.new
        states[platform].update({
            "status": "running", "new": progress.new, "target": progress.target, "percent": progress.percent,
            "seen": progress.seen, "duplicate": progress.duplicate, "filtered": progress.filtered,
            "parse_failed": progress.parse_failed, "save_failed": progress.save_failed,
            "keyword": progress.keyword, "city": progress.city, "page": progress.page,
            "max_pages": progress.max_pages, "phase": progress.phase, "reason_code": progress.reason_code,
            "message": progress.message,
            "city_results": progress.city_results, "city_elapsed_ms": progress.city_elapsed_ms,
            "next_check_ms": progress.next_check_ms, "last_window_new": progress.last_window_new,
            "city_new_total": progress.city_new_total,
        })
        callback = self.config.get("_workbench_collect_progress")
        state = {
            **self._counts(progress), "progress": {
                "run_id": self.run_id, "outcome": "running", "current_platform": platform,
                "platform_index": progress.platform_index, "platform_total": progress.platform_total,
                "platforms": deepcopy(states),
            },
        }
        if callable(callback):
            callback(state)
        self._persist(states, [*all_new_ids, *platform_new_ids], platform)

    def _emit_scoring(self, states: dict[str, dict[str, Any]], new_ids: list[str]) -> None:
        log = self.config.get("_workbench_log")
        if callable(log):
            log(f"开始 AI 评分：本轮采集已结束，处理 {len(new_ids)} 个新增岗位")
        callback = self.config.get("_workbench_collect_progress")
        if callable(callback):
            callback({
                "seen": sum(int(value.get("seen") or 0) for value in states.values()),
                "new": len(new_ids),
                "duplicate": sum(int(value.get("duplicate") or 0) for value in states.values()),
                "filtered": sum(int(value.get("filtered") or 0) for value in states.values()),
                "parse_failed": sum(int(value.get("parse_failed") or 0) for value in states.values()),
                "save_failed": sum(int(value.get("save_failed") or 0) for value in states.values()),
                "progress": {"run_id": self.run_id, "outcome": "scoring", "current_platform": "", "platforms": deepcopy(states)},
            })

    def _persist(
        self,
        states: dict[str, dict[str, Any]],
        new_ids: list[str],
        current_platform: str,
        *,
        status: str | None = None,
        stop_reason: str | None = None,
        error: str | None = None,
    ) -> None:
        update_collection_run(
            self.db_path, self.run_id, status=status, platform_states=states,
            collected_job_ids=list(dict.fromkeys(new_ids)), current_platform=current_platform,
            stop_reason=stop_reason, error=error,
        )
