"""Configuration loader for BossHunter."""

import math
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import yaml

from bosshunter.job_filters import validate_hr_activity_config


_CONFIG_IO_LOCK = threading.RLock()


# BOSS直聘城市编码映射
CITY_CODES: dict[str, str] = {
    # BOSS直聘全国搜索（站点城市选择器未展示，但搜索接口支持该编码）
    "全国": "100010000",
    "北京": "101010100",
    "上海": "101020100",
    "深圳": "101280600",
    "广州": "101280100",
    "杭州": "101210100",
    "成都": "101270100",
    "武汉": "101200100",
    "南京": "101190100",
    "西安": "101110100",
    "苏州": "101190400",
    "天津": "101030100",
    "重庆": "101040100",
    "郑州": "101180100",
    "长沙": "101250100",
    "东莞": "101281600",
    "佛山": "101280800",
    "合肥": "101220100",
    "厦门": "101230200",
    "青岛": "101120200",
    "大连": "101070200",
}


SUPPORTED_AI_PROVIDERS = {"anthropic", "openai_compatible", "local_cli"}
AI_SERVICE_PRESETS: dict[str, dict[str, object]] = {
    "codex_cli": {"provider": "local_cli", "label": "本机 Codex", "base_url": "", "key_env": ""},
    "claude_cli": {"provider": "local_cli", "label": "本机 Claude Code", "base_url": "", "key_env": ""},
    "anthropic": {
        "provider": "anthropic",
        "label": "Claude / Anthropic",
        "base_url": "",
        "key_env": "ANTHROPIC_API_KEY",
        "missing_model": "inherit",
    },
    "deepseek": {
        "provider": "openai_compatible",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "key_env": "DEEPSEEK_API_KEY",
        "missing_model": "inherit",
    },
    "doubao": {
        "provider": "openai_compatible",
        "label": "豆包 / 火山方舟",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "key_env": "ARK_API_KEY",
        "missing_model": "inherit",
    },
    "opencode_go": {
        "provider": "openai_compatible",
        "label": "OpenCode Go / Zen",
        "base_url": "https://opencode.ai/zen/go/v1",
        "key_env": "OPENCODE_API_KEY",
        # 该网关的生成接口要求非空的 x-opencode-session 才会路由，
        # 否则一律返回 400 MissingSessionID；/models 列表接口不要求。
        "required_headers": {"x-opencode-session": "bosshunter"},
    },
    "custom": {
        "provider": "openai_compatible",
        "label": "自定义服务（任意兼容模型）",
        "base_url": "",
        "key_env": "OPENAI_API_KEY",
        "missing_model": "inherit",
    },
}

# Presets are conveniences; the custom service can select either API protocol.
# All endpoints and model IDs remain editable, including remote deployments.
for _service, _label, _base_url, _key_env in (
    ("openai", "OpenAI", "https://api.openai.com/v1", "OPENAI_API_KEY"),
    ("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    ("qwen", "通义千问 / 阿里云百炼", "https://dashscope.aliyuncs.com/compatible-mode/v1", "DASHSCOPE_API_KEY"),
    ("moonshot", "Kimi / Moonshot", "https://api.moonshot.ai/v1", "MOONSHOT_API_KEY"),
    ("zhipu", "智谱 GLM", "https://open.bigmodel.cn/api/paas/v4", "ZHIPU_API_KEY"),
    ("minimax", "MiniMax", "https://api.minimax.io/v1", "MINIMAX_API_KEY"),
    ("siliconflow", "硅基流动", "https://api.siliconflow.cn/v1", "SILICONFLOW_API_KEY"),
    ("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    ("ollama", "Ollama（本地或远程）", "http://127.0.0.1:11434/v1", "OLLAMA_API_KEY"),
    ("lmstudio", "LM Studio（本地或远程）", "http://127.0.0.1:1234/v1", "LMSTUDIO_API_KEY"),
):
    AI_SERVICE_PRESETS[_service] = {
        "provider": "openai_compatible", "label": _label,
        "base_url": _base_url, "key_env": _key_env,
    }

_DEFAULT_MODELS = {"anthropic": "claude-sonnet-4-6", "opencode_go": "deepseek-v4.1-flash"}

for _service, _preset in AI_SERVICE_PRESETS.items():
    _preset["default_model"] = _DEFAULT_MODELS.get(_service, "")
    _preset["auth_mode"] = "none" if _service in {"ollama", "lmstudio"} else "api_key"
    _preset["token_limit_field"] = "max_completion_tokens" if _service == "openai" else "max_tokens"

SUPPORTED_AI_SERVICES = set(AI_SERVICE_PRESETS)

AI_CREDENTIAL_FIELDS = ("api_key", "auth_token", "local_cli_grant")


DEFAULTS: dict[str, Any] = {
    "profile": {
        "resume_path": "./resume.md",
        "resume_output_dir": "./data/resumes",
        "target_cities": ["北京"],
        "education": "",
        "recruitment_type": "",
        "greeting_preference": "",
        "ai_greeting_enabled": True,
        "fixed_greeting": "",
        "salary_min": 0,
        "salary_max": 0,
        "salary_ceil_ratio": 1.5,
        "filter_unparsed_salary": True,
        "hr_active_max_days": 0,
        "allow_internship": False,
        "hr_active_keep_unknown": True,
        "deal_breakers": [],
        "jd_deal_breakers": [],
        "blocked_companies": [],
    },
    "search": {
        "keywords": [],
        "cities": [],  # Empty = fallback to profile.target_cities
        "city_codes": {},
        "max_pages": 3,
        "sort": "default",
        "filters": {},
    },
    "collection": {
        "default_order": ["boss"],
        "auto_score_default": False,
        "daily_search_page_limit": 60,
        "daily_detail_page_limit": 900,
        "max_consecutive_page_failures": 3,
        "risk_pause_min_minutes": 5,
        "risk_pause_max_minutes": 10,
        "collection_delay_multiplier": 1.5,
        "delivery_cooldown_min_minutes": 5,
        "delivery_cooldown_max_minutes": 15,
    },
    "platforms": {
        "boss": {
            "enabled": True,
            "search": {
                "keywords": [],
                "cities": [],
                "city_codes": {},
                "max_pages": 3,
                "sort": "default",
                "filters": {},
                "city_yield_policy": {"enabled": True, "warmup_minutes": 10, "window_minutes": 5, "min_new_jobs": 5},
            },
        },
        "zhilian": {
            "enabled": False,
            "search": {
                "keywords": [],
                "cities": [],
                "city_codes": {},
                "max_pages": 3,
                "sort": "default",
            },
        },
        "51job": {
            "enabled": False,
            "search": {
                "keywords": [],
                "cities": ["上海"],
                "city_codes": {"上海": "020000"},
                "max_pages": 1,
                "sort": "default",
            },
        },
        "yupao": {
            "enabled": False,
            "search": {"keywords": [], "cities": [], "city_codes": {}, "max_pages": 1, "sort": "default"},
        },
        "liepin": {
            "enabled": False,
            "search": {
                "keywords": [],
                "cities": [],
                "city_codes": {},
                "max_pages": 1,
                "sort": "default",
            },
        },
    },
    "scoring": {
        "threshold": 71,
        "max_candidates": 20,
    },
    "throttle": {
        "daily_limit": 30,
        "interval_min": 60,
        "interval_max": 180,
        "browse_before_greet": True,
        "browse_duration_min": 15,
        "browse_duration_max": 30,
        "send_windows": ["09:00-16:00"],
        "day_off_probability": 0.05,
    },
    "ai": {
        "provider": "anthropic",
        "service": "anthropic",
        "model": "claude-sonnet-4-6",
        "thinking": "auto",
        "thinking_budget": 2048,
        "timeout_seconds": 180,
        "scoring_max_tokens": 8192,
        "scoring_max_attempts": 2,
        "scoring_concurrency": 1,
        "scoring_second_review": False,
        "greeting_max_tokens": 8192,
        "greeting_review_max_tokens": 4096,
        "greeting_max_attempts": 2,
        "greeting_review_threshold": 7.0,
        "greeting_style_suggestions": False,
    },
    "monitor": {
        "interval": 30,  # 分钟
        "initial_cooldown_minutes": 10,
        "chat_url": "https://www.zhipin.com/web/geek/chat",
        "max_conversations_per_cycle": 5,
        "max_consecutive_page_failures": 3,
        "max_resume_sends_per_cycle": 5,
        "auto_reply_hr_questions": False,
    },
    "follow_up": {
        "enabled": False,
        "interval_hours": 48,
        "skip_weekends": True,
    },
    "dedup": {
        "history_file": "./data/history.jsonl",
    },
    "safety": {
        "daily_platform_page_limit": 1100,
        "risk_lock_minutes": 10,
    },
    "browser": {
        "runtime": "builtin",
        "proxy_host": "127.0.0.1",
        "proxy_port": 3456,
        "chrome_ports": [9222, 9229, 9333],
        "auto_start_proxy": True,
        "enable_port_guard": True,
        "site_patterns": True,
    },
}


def credentials_path_for(config_path: Path | None = None) -> Path:
    """Return the local credentials file paired with a config file."""
    config_path = Path(config_path or "config.yaml")
    stem = config_path.stem.lstrip(".") or "config"
    return config_path.with_name(f".{stem}.credentials.yaml")


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load public settings plus local credentials, falling back to defaults."""
    cfg = _deep_copy_dict(DEFAULTS)
    config_path = Path(config_path or "config.yaml")

    # Load the private file first so a not-yet-migrated config.yaml remains the
    # source of truth until startup moves its legacy credential fields.
    credentials = _load_yaml_mapping(credentials_path_for(config_path))
    if credentials:
        _deep_merge(cfg, credentials)

    user_cfg = _load_yaml_mapping(config_path)
    if user_cfg:
        _deep_merge(cfg, user_cfg)
    _normalize_config_sections(cfg)
    user_ai = user_cfg.get("ai") if isinstance(user_cfg.get("ai"), dict) else {}
    service = cfg["ai"].get("service")
    # A hand-edited non-string service must reach _validate_ai_provider as a
    # readable ValueError, not crash here on an unhashable dict lookup.
    preset = AI_SERVICE_PRESETS.get(service, {}) if isinstance(service, str) else {}
    # Only legacy presets inherit the global model when the field is absent.
    if preset.get("missing_model") != "inherit" and "model" not in user_ai:
        cfg["ai"]["model"] = preset.get("default_model", "")
    if preset.get("provider") == "local_cli":
        cfg["_local_ai_config_path"] = str(config_path.resolve())
    if cfg["ai"].get("service") == "custom" and "provider" not in user_ai:
        cfg["ai"]["provider"] = "openai_compatible"
    _validate_ai_provider(cfg)
    # Older versions accepted quoted integers and had no upper bound.
    days = cfg["profile"].get("hr_active_max_days")
    if isinstance(days, str) and days.strip().isdecimal():
        days = int(days.strip())
    if isinstance(days, float) and days.is_integer():
        days = int(days)
    # Keep legacy files readable. New UI writes are strictly validated separately.
    cfg["profile"]["hr_active_max_days"] = max(0, days) if type(days) is int else 0
    validate_hr_activity_config(cfg["profile"], stored=True)
    validate_config_send_windows(cfg)
    return cfg


def save_config(config: dict[str, Any], config_path: Path | None = None) -> None:
    """Persist settings without writing AI credentials to config.yaml."""
    with _CONFIG_IO_LOCK:
        validate_config_send_windows(config)
        config_path = Path(config_path or "config.yaml")
        public_config = _deep_copy_dict(config)
        _normalize_internship_salary_filter(public_config)
        ai_cfg = public_config.get("ai")
        credentials: dict[str, Any] = {}
        if isinstance(ai_cfg, dict):
            for field in AI_CREDENTIAL_FIELDS:
                value = ai_cfg.pop(field, None)
                if value is not None and str(value).strip():
                    credentials[field] = value

        private_path = credentials_path_for(config_path)
        if credentials:
            _write_yaml_atomic(private_path, {"ai": credentials})

        _write_yaml_atomic(config_path, public_config)

        if not credentials:
            try:
                private_path.unlink()
            except FileNotFoundError:
                pass


def validate_config_send_windows(config: dict[str, Any]) -> None:
    """Reject invalid windows before persisting settings or starting a task."""
    from bosshunter.throttle import validate_send_windows

    throttle = config.get("throttle", {})
    if not isinstance(throttle, dict):
        raise ValueError("throttle 必须是配置对象")  # noqa: TRY004 - configuration validation reports ValueError
    validate_send_windows(throttle.get("send_windows", DEFAULTS["throttle"]["send_windows"]))


def migrate_legacy_credentials(config_path: Path | None = None) -> bool:
    """Move credentials out of an existing config.yaml on the next startup."""
    config_path = Path(config_path or "config.yaml")
    public_config = _load_yaml_mapping(config_path)
    _normalize_internship_salary_filter(public_config)
    ai_cfg = public_config.get("ai")
    if not isinstance(ai_cfg, dict):
        return False

    legacy_values = {field: ai_cfg.pop(field) for field in AI_CREDENTIAL_FIELDS if field in ai_cfg}
    if not legacy_values:
        return False

    private_path = credentials_path_for(config_path)
    private_config = _load_yaml_mapping(private_path)
    private_ai = private_config.setdefault("ai", {})
    if not isinstance(private_ai, dict):
        private_ai = {}
        private_config["ai"] = private_ai
    for field, value in legacy_values.items():
        if value is not None and str(value).strip():
            private_ai[field] = value
        else:
            private_ai.pop(field, None)

    if private_ai:
        _write_yaml_atomic(private_path, private_config)
    _write_yaml_atomic(config_path, public_config)
    if not private_ai:
        try:
            private_path.unlink()
        except FileNotFoundError:
            pass
    return True


def _load_yaml_mapping(path: Path) -> dict[str, Any]:
    with _CONFIG_IO_LOCK:
        if not path.exists():
            return {}
        with open(path, encoding="utf-8") as f:
            text = f.read()
        # Release the Windows read handle before parsing so concurrent saves can
        # atomically replace the file while YAML processing is in progress.
        content = yaml.safe_load(text) or {}
        return content if isinstance(content, dict) else {}


def _write_yaml_atomic(path: Path, data: dict[str, Any]) -> None:
    """Atomically write a local YAML file with owner-only permissions."""
    with _CONFIG_IO_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                yaml.safe_dump(data, temporary, allow_unicode=True, default_flow_style=False, sort_keys=False)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.chmod(temporary_path, 0o600)
            for attempt in range(6):
                try:
                    os.replace(temporary_path, path)
                    temporary_path = None
                    break
                except OSError as exc:
                    # Windows readers (including antivirus/indexers) can briefly
                    # prevent replacement. Keep the original intact and retry only
                    # access/sharing/lock errors, with a bounded total wait of 1.15s.
                    if getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == 5:
                        raise
                    time.sleep(min(0.05 * 2**attempt, 0.4))
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass


def _normalize_internship_salary_filter(config: dict[str, Any]) -> None:
    """Daily internship pay must not be rejected as an unparsed monthly salary."""
    profile = config.get("profile")
    if isinstance(profile, dict) and profile.get("allow_internship") is True:
        profile["filter_unparsed_salary"] = False


def _normalize_config_sections(config: dict[str, Any]) -> dict[str, Any]:
    """Replace malformed sections and discard retired collection-count settings."""
    for section, defaults in DEFAULTS.items():
        if isinstance(defaults, dict) and not isinstance(config.get(section), dict):
            config[section] = _deep_copy_dict(defaults)

    _normalize_internship_salary_filter(config)
    _normalize_search_filters(config)
    _normalize_legacy_send_windows(config)
    return remove_retired_collection_settings(config)


def _filter_value_text(value: Any) -> str:
    """Text for one search-filter entry, or "" for non-scalar entries."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and math.isfinite(value):
        return str(int(value)) if value.is_integer() else str(value)
    return ""


def _normalize_filter_mapping(filters: Any) -> dict[str, list[str]]:
    if not isinstance(filters, dict):
        return {}
    normalized: dict[str, list[str]] = {}
    for key, value in filters.items():
        if not isinstance(key, str) or not key.strip():
            continue
        # A scalar string is the legacy comma-separated form the BOSS
        # collector splits; keep that meaning instead of one bogus label.
        entries = value if isinstance(value, list) else re.split(r"[,，、;；]", value) if isinstance(value, str) else [value]
        cleaned: list[str] = []
        for entry in entries:
            text = _filter_value_text(entry)
            if text and text not in cleaned:
                cleaned.append(text)
        if cleaned:
            normalized.setdefault(key.strip(), []).extend(
                text for text in cleaned if text not in normalized.get(key.strip(), [])
            )
    return normalized


def _normalize_search_filters(config: dict[str, Any]) -> None:
    """Drop non-scalar search-filter entries at load time.

    The BOSS collector whitelists filter labels, but raw-config consumers
    (internship guard in prefilter/sender/web) read the mapping as stored:
    ``job_type: ["实习", {bad: 1}]`` searched internship-only while the
    guard saw a non-string entry and reported not internship-only.
    Cleaning here keeps every consumer on the same values.
    """
    search = config.get("search")
    if isinstance(search, dict) and "filters" in search:
        search["filters"] = _normalize_filter_mapping(search["filters"])
    platforms = config.get("platforms")
    if isinstance(platforms, dict):
        for platform in platforms.values():
            if not isinstance(platform, dict):
                continue
            platform_search = platform.get("search")
            if isinstance(platform_search, dict) and "filters" in platform_search:
                platform_search["filters"] = _normalize_filter_mapping(platform_search["filters"])


def _normalize_legacy_send_windows(config: dict[str, Any]) -> None:
    """Normalize old one-digit-hour windows before strict validation."""
    throttle = config.get("throttle")
    windows = throttle.get("send_windows") if isinstance(throttle, dict) else None
    if not isinstance(windows, list):
        return
    normalized: list[Any] = []
    for window in windows:
        if not isinstance(window, str):
            normalized.append(window)
            continue
        match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", window)
        if not match:
            normalized.append(window)
            continue
        start_hour, start_minute, end_hour, end_minute = match.groups()
        normalized.append(f"{int(start_hour):02d}:{start_minute}-{int(end_hour):02d}:{end_minute}")
    throttle["send_windows"] = normalized


def remove_retired_collection_settings(config: dict[str, Any]) -> dict[str, Any]:
    """Remove collection-count settings that are no longer supported."""

    # These settings existed briefly, but a result-count limit is not a page-access
    # safety control. Ignore stale values so old config files cannot re-enable it or
    # make the removed fields reappear in the Web UI/API.
    collection = config.get("collection", {})
    collection.pop("daily_new_jobs_limit", None)
    collection.pop("default_target_count", None)
    if "delivery_cooldown_min_minutes" in collection or "delivery_cooldown_max_minutes" in collection:
        collection.pop("delivery_cooldown_minutes", None)
    search = config.get("search", {})
    search.pop("target_count", None)
    platforms = config.get("platforms", {})
    for platform_config in platforms.values():
        if isinstance(platform_config, dict):
            platform_search = platform_config.get("search", {})
            if isinstance(platform_search, dict):
                platform_search.pop("target_count", None)
    return config


def _validate_ai_provider(config: dict[str, Any]) -> None:
    """Fail fast when the configured AI provider is not supported."""
    ai_cfg = config.get("ai", {})
    provider = ai_cfg.get("provider", "anthropic")
    if not isinstance(provider, str) or provider not in SUPPORTED_AI_PROVIDERS:
        raise ValueError("当前版本支持 Anthropic、OpenAI 兼容接口或本机 AI 工具。")
    service = ai_cfg.get("service", "anthropic")
    if provider == "openai_compatible" and service == "anthropic":
        # Legacy configs only had `provider`; preserve them as custom OpenAI-compatible.
        ai_cfg["service"] = "custom"
        service = "custom"
    if not isinstance(service, str) or service not in SUPPORTED_AI_SERVICES:
        raise ValueError("未知 AI 服务商，请选择服务商预设或使用 custom 自定义服务。")
    expected_provider = AI_SERVICE_PRESETS[service]["provider"]
    if service != "custom" and provider != expected_provider:
        ai_cfg["provider"] = expected_provider
    if service == "custom" and provider == "local_cli":
        raise ValueError("自定义服务请选择 OpenAI 兼容或 Anthropic 协议。")
    auth_mode = ai_cfg.get("auth_mode", AI_SERVICE_PRESETS[service]["auth_mode"])
    if not isinstance(auth_mode, str) or auth_mode not in {"api_key", "none"}:
        raise ValueError("AI 认证方式仅支持 api_key 或 none。")
    if auth_mode == "none" and ai_cfg["provider"] != "openai_compatible":
        raise ValueError("无需认证模式仅适用于 OpenAI 兼容接口。")
    token_field = ai_cfg.get("token_limit_field", AI_SERVICE_PRESETS[service]["token_limit_field"])
    if not isinstance(token_field, str) or token_field not in {"max_tokens", "max_completion_tokens"}:
        raise ValueError("输出 Token 参数仅支持 max_tokens 或 max_completion_tokens。")


def _deep_copy_dict(d: dict) -> dict:
    result = {}
    for k, v in d.items():
        # Runtime provenance is retained by task deepcopy(), never persisted.
        if k == "_local_ai_config_path":
            continue
        if isinstance(v, dict):
            result[k] = _deep_copy_dict(v)
        elif isinstance(v, list):
            result[k] = v[:]
        else:
            result[k] = v
    return result


def _deep_merge(base: dict, override: dict) -> None:
    """Recursively merge override into base."""
    for k, v in override.items():
        if k in base and isinstance(base[k], dict) and isinstance(v, dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
