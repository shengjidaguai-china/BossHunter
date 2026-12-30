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
    _normalize_ai_model(cfg, preset)
    if preset.get("provider") == "local_cli":
        cfg["_local_ai_config_path"] = str(config_path.resolve())
    if cfg["ai"].get("service") == "custom" and "provider" not in user_ai:
        cfg["ai"]["provider"] = "openai_compatible"
    _validate_ai_provider(cfg)
    _validate_ai_base_url(cfg)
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


def _profile_bool(value: Any, *, default: bool) -> bool:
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


def _normalize_profile_bool_fields(config: dict[str, Any]) -> None:
    """Parse quoted YAML booleans in profile switches before any consumer.

    Hand-written ``allow_internship: "false"`` otherwise stays a truthy
    string: collectors using ``bool()`` let internship jobs through while
    the strict ``is True`` checks block them, and ``"true"`` is blocked by
    the strict checks despite the user's intent.  Normalize every profile
    field whose default is a bool so all consumers see a real bool.
    """
    profile = config.get("profile")
    if not isinstance(profile, dict):
        return
    for key, default in DEFAULTS["profile"].items():
        if isinstance(default, bool) and key in profile:
            profile[key] = _profile_bool(profile[key], default=default)


def _normalize_internship_salary_filter(config: dict[str, Any]) -> None:
    """Daily internship pay must not be rejected as an unparsed monthly salary."""
    profile = config.get("profile")
    if isinstance(profile, dict) and profile.get("allow_internship") is True:
        profile["filter_unparsed_salary"] = False


def _normalize_ai_model(config: dict[str, Any], preset: dict[str, Any]) -> None:
    """Coerce a hand-edited non-string ai.model back to a usable model name.

    A mapping/list model otherwise survives loading: the Anthropic path
    crashes on the unhashable cache key and the OpenAI-compatible path sends
    the container's repr as the model name. Numeric scalars (unquoted YAML
    model versions) keep working via str().
    """
    model = config["ai"].get("model")
    if isinstance(model, str):
        return
    if isinstance(model, (int, float)) and not isinstance(model, bool):
        config["ai"]["model"] = str(model)
        return
    # Mirror the absent-model behaviour: legacy presets inherit the global
    # default, others fall back to their own (possibly empty) default.
    if preset.get("missing_model") == "inherit" or not preset:
        config["ai"]["model"] = DEFAULTS["ai"]["model"]
    else:
        config["ai"]["model"] = preset.get("default_model", "")
def _normalize_profile_text_fields(config: dict[str, Any]) -> None:
    """Fall back to defaults for non-string profile text fields.

    Hand-edited YAML can turn ``education``/``recruitment_type``/
    ``fixed_greeting``/``resume_path`` etc. into mappings, lists or numbers.
    Downstream consumers assume strings: the scorer maps
    ``recruitment_type`` through a dict lookup (unhashable list/dict values
    crash the whole scoring batch), ``education`` lands in the prompt as a
    Python repr, and ``Path(resume_path)`` / ``fixed_greeting.strip()``
    raise TypeError/AttributeError far from the cause.
    """
    profile = config.get("profile")
    if not isinstance(profile, dict):
        return
    for field, default in DEFAULTS["profile"].items():
        if isinstance(default, str) and not isinstance(profile.get(field), str):
            profile[field] = default
def _normalize_throttle_browser_bool_fields(config: dict[str, Any]) -> None:
    """Parse throttle/browser boolean switches written as quoted strings.

    Hand-edited YAML such as ``browse_before_greet: "false"`` or
    ``auto_start_proxy: "off"`` otherwise reaches truthiness checks as a
    non-empty string, so the switch the user meant to turn off stays on
    (pre-send browsing, proxy auto-start, port guard).  Fields whose
    default is a bool are parsed uniformly: bools pass through, 0/1 and
    ``false/off/no/0`` / ``true/on/yes/1`` strings (case/space
    insensitive) resolve to real bools, anything else falls back to the
    field default.
    """
    for section in ("throttle", "browser"):
        values = config.get(section)
        defaults = DEFAULTS.get(section)
        if not isinstance(values, dict) or not isinstance(defaults, dict):
            continue
        for key, default in defaults.items():
            if not isinstance(default, bool) or key not in values:
                continue
            value = values[key]
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)) and value in (0, 1):
                values[key] = bool(value)
            elif isinstance(value, str) and value.strip().lower() in {
                "false",
                "off",
                "no",
                "0",
            }:
                values[key] = False
            elif isinstance(value, str) and value.strip().lower() in {
                "true",
                "on",
                "yes",
                "1",
            }:
                values[key] = True
            else:
                values[key] = default


def _normalize_config_sections(config: dict[str, Any]) -> dict[str, Any]:
    """Replace malformed sections and discard retired collection-count settings."""
    _restore_malformed_sections(config, DEFAULTS)

    _normalize_profile_bool_fields(config)
    _normalize_list_settings(config, DEFAULTS)
    _normalize_profile_text_fields(config)
    _normalize_throttle_browser_bool_fields(config)
    _normalize_internship_salary_filter(config)
    _normalize_list_elements(config)
    _normalize_city_codes(config)
    _normalize_ai_bool_fields(config)
    _normalize_platform_enabled(config)
    _normalize_search_filters(config)
    _normalize_legacy_send_windows(config)
    _normalize_scoring_threshold(config)
    return remove_retired_collection_settings(config)


def _restore_malformed_sections(config: dict[str, Any], defaults: dict[str, Any]) -> None:
    """Restore defaults wherever a nested mapping was hand-edited to a scalar.

    Top-level sections were already guarded, but e.g. ``platforms.boss: hello``
    or ``platforms.boss.search: hello`` survived loading and crashed downstream
    code that unpacks those mappings. Walk the defaults tree so every level
    that must be a mapping falls back to its default when it is not one.
    """
    for key, default in defaults.items():
        if not isinstance(default, dict):
            continue
        if not isinstance(config.get(key), dict):
            config[key] = _deep_copy_dict(default)
        else:
            _restore_malformed_sections(config[key], default)
def _normalize_list_settings(config: dict[str, Any], defaults: dict[str, Any]) -> None:
    """Wrap scalar values for list settings instead of iterating them.

    Hand-written YAML often writes ``target_cities: 北京``,
    ``default_order: zhilian``, ``chrome_ports: '9222'`` or a single
    ``send_windows`` string. Left as scalars, downstream iteration walks the
    string character by character (cities 北/京, ports 9,2,2,2), an int
    port crashes the join, and a scalar send window fails config loading
    outright. A bare scalar is the single intended entry, matching how
    scalar deal-breaker config is already treated; anything else malformed
    (null, mapping, bool) falls back to the default list.
    """
    for key, default in defaults.items():
        if key not in config:
            continue
        value = config[key]
        if isinstance(default, dict):
            if isinstance(value, dict):
                _normalize_list_settings(value, default)
        elif isinstance(default, list) and not isinstance(value, list):
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                config[key] = [value]
            else:
                config[key] = default[:]
def _normalize_scoring_threshold(config: dict[str, Any]) -> None:
    """Keep a hand-edited threshold from crashing score comparisons downstream.

    ``scoring.threshold: high`` used to survive loading, then
    ``result.score >= threshold`` in the scorer raised TypeError and the web
    routes' ``int(threshold)`` raised ValueError. Numeric strings keep working
    (legacy quoted integers), finite numbers are clamped to the 0-100 slider
    range, and anything else falls back to the default.
    """
    scoring = config.get("scoring")
    if not isinstance(scoring, dict):
        return
    default = DEFAULTS["scoring"]["threshold"]
    value = scoring.get("threshold", default)
    if isinstance(value, bool):
        scoring["threshold"] = default
        return
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            scoring["threshold"] = default
            return
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        scoring["threshold"] = default
        return
    clamped = min(100, max(0, value))
    scoring["threshold"] = int(clamped) if float(clamped).is_integer() else clamped
    _normalize_throttle_daily_limit(config)
    return remove_retired_collection_settings(config)


def _normalize_throttle_daily_limit(config: dict[str, Any]) -> None:
    """Coerce a hand-edited daily_limit to a usable non-negative int.

    sender/recontact/web all do arithmetic or int() on this value, so a
    quoted "30", null, or a list in config.yaml otherwise crashes the send
    path with TypeError. Numeric strings keep their value; anything
    unparseable or non-finite falls back to the default.
    """
    throttle = config.get("throttle")
    if not isinstance(throttle, dict) or "daily_limit" not in throttle:
        return
    value = throttle["daily_limit"]
    default = DEFAULTS["throttle"]["daily_limit"]
    if isinstance(value, bool):
        throttle["daily_limit"] = default
        return
    try:
        number = float(value.strip()) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        throttle["daily_limit"] = default
        return
    throttle["daily_limit"] = max(int(number), 0) if math.isfinite(number) else default
def _normalize_list_elements(config: dict[str, Any]) -> None:
    """Drop non-scalar elements from list settings instead of leaking reprs.

    Hand-edited YAML such as ``target_cities: [123, {name: 成都}]`` used to
    pass through loading untouched; downstream ``str()`` coercion then
    searched for ``"{'name': '成都'}"`` / ``"True"`` / ``"None"`` as a city
    or keyword. String lists keep strings (stripped) and numbers (as text);
    bool/None/mapping/nested-list elements are dropped. The integer
    ``chrome_ports`` list keeps only valid ports and falls back to the
    default when nothing usable remains. ``throttle.send_windows`` is left
    alone: its strict validation must keep rejecting malformed windows
    rather than silently removing a sending restriction.
    """

    def clean(value: Any, defaults: Any, path: tuple[str, ...]) -> Any:
        if isinstance(defaults, dict):
            if isinstance(value, dict):
                for key, child_defaults in defaults.items():
                    if key in value:
                        value[key] = clean(value[key], child_defaults, (*path, key))
            return value
        if not isinstance(defaults, list) or not isinstance(value, list):
            return value
        if path == ("throttle", "send_windows"):
            return value
        if defaults and all(type(item) is int for item in defaults):
            ports: list[int] = []
            for item in value:
                port: int | None = None
                if type(item) is int:
                    port = item
                elif isinstance(item, float) and math.isfinite(item) and item.is_integer():
                    port = int(item)
                elif isinstance(item, str) and item.strip().isdecimal():
                    port = int(item.strip())
                if port is not None and 1 <= port <= 65535:
                    ports.append(port)
            return ports or list(defaults)
        cleaned: list[str] = []
        for item in value:
            if isinstance(item, str):
                text = item.strip()
            elif type(item) is int or (isinstance(item, float) and math.isfinite(item)):
                text = str(item)
            else:
                continue
            if text:
                cleaned.append(text)
        return cleaned

    clean(config, DEFAULTS, ())
def _city_code_text(value: Any) -> str:
    """Return a city name/code only for scalar values, else an empty string."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return str(int(value))
    return ""


def _normalize_city_codes(config: dict[str, Any]) -> None:
    """Drop non-scalar city_codes entries instead of stringifying them later.

    Hand-edited YAML such as ``city_codes: {成都: {code: 101270100}}`` used to
    pass loading untouched; downstream ``str()`` coercion then turned the
    mapping into its repr, which is truthy and blocks the catalog-code
    fallback. A whole non-mapping value falls back to the default mapping.
    """
    searches: list[tuple[dict[str, Any], dict[str, Any]]] = []
    search = config.get("search")
    if isinstance(search, dict):
        searches.append((search, DEFAULTS["search"]["city_codes"]))
    platforms = config.get("platforms")
    if isinstance(platforms, dict):
        for platform, platform_config in platforms.items():
            if not isinstance(platform_config, dict):
                continue
            platform_search = platform_config.get("search")
            if not isinstance(platform_search, dict) or "city_codes" not in platform_search:
                continue
            default_platform = DEFAULTS["platforms"].get(platform, {})
            default_search = default_platform.get("search", {}) if isinstance(default_platform, dict) else {}
            searches.append((platform_search, default_search.get("city_codes", {})))
    for search_config, default_codes in searches:
        codes = search_config.get("city_codes")
        if not isinstance(codes, dict):
            search_config["city_codes"] = dict(default_codes)
            continue
        search_config["city_codes"] = {
            city: code
            for raw_city, raw_code in codes.items()
            if (city := _city_code_text(raw_city)) and (code := _city_code_text(raw_code))
        }
def _normalize_ai_bool_fields(config: dict[str, Any]) -> None:
    """Parse quoted ai switches so "false"/"true" match downstream checks.

    Consumers disagree on truthiness: greeting_style_suggestions uses
    ``is not False`` (so the string "false" enables it) while
    scoring_second_review uses ``is True`` (so "true"/1 never enable it).
    Normalizing to real booleans at load time fixes both directions.
    """
    ai = config.get("ai")
    if not isinstance(ai, dict):
        return
    for key, default in DEFAULTS["ai"].items():
        if not isinstance(default, bool) or key not in ai:
            continue
        value = ai[key]
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)) and value in (0, 1):
            ai[key] = bool(value)
        elif isinstance(value, str) and value.strip().lower() in {"false", "off", "no", "0"}:
            ai[key] = False
        elif isinstance(value, str) and value.strip().lower() in {"true", "on", "yes", "1"}:
            ai[key] = True
        else:
            ai[key] = default
def _normalize_platform_enabled(config: dict[str, Any]) -> None:
    """Parse quoted platform switches so ``"false"`` cannot enable a platform.

    Consumers test ``platforms.<name>.enabled`` by truthiness, so a hand-edited
    YAML string such as ``enabled: "false"`` would silently turn a disabled
    platform on (and make BOSS impossible to switch off).  Parse the usual
    boolean spellings at load time; malformed values fall back to the
    platform default (unknown platforms default to disabled).
    """
    platforms = config.get("platforms")
    if not isinstance(platforms, dict):
        return
    defaults = DEFAULTS["platforms"]
    for name, platform_config in platforms.items():
        if not isinstance(platform_config, dict) or "enabled" not in platform_config:
            continue
        default = defaults.get(name, {}).get("enabled", False)
        value = platform_config["enabled"]
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)) and value in (0, 1):
            platform_config["enabled"] = bool(value)
        elif isinstance(value, str) and value.strip().lower() in {"false", "off", "no", "0"}:
            platform_config["enabled"] = False
        elif isinstance(value, str) and value.strip().lower() in {"true", "on", "yes", "1"}:
            platform_config["enabled"] = True
        else:
            platform_config["enabled"] = default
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
    _normalize_keyword_start(config)
    return remove_retired_collection_settings(config)


def _keyword_start_value(value: Any) -> int | None:
    """Parse one hand-written keyword cursor, or None when unusable."""
    if type(value) is int:
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer() and value >= 0:
        return int(value)
    if isinstance(value, str) and value.strip().isdecimal():
        return int(value.strip())
    return None


def _normalize_keyword_start(config: dict[str, Any]) -> None:
    """Drop malformed keyword cursors instead of failing collection later.

    ``keyword_start`` is session state, but a hand-edited config can carry it
    under ``search``/``platforms.*.search``. The orchestrator strictly
    rejects non-integer or out-of-range cursors, so one quoted ``"1"`` or a
    cursor left over after shrinking ``keywords`` would abort the whole
    collection with an opaque error. Clean it at load: numeric strings and
    integral floats become ints, unusable entries are dropped (that city
    simply restarts from the first keyword), and a non-mapping value
    becomes an empty mapping. Locations without the key are left alone.
    """
    searches: list[Any] = [config.get("search")]
    platforms = config.get("platforms")
    if isinstance(platforms, dict):
        searches.extend(
            platform.get("search") if isinstance(platform, dict) else None
            for platform in platforms.values()
        )
    for search in searches:
        if not isinstance(search, dict) or "keyword_start" not in search:
            continue
        cursor = search["keyword_start"]
        if not isinstance(cursor, dict):
            search["keyword_start"] = {}
            continue
        keywords = search.get("keywords")
        limit = len(keywords) if isinstance(keywords, list) and keywords else None
        cleaned: dict[str, int] = {}
        for city, value in cursor.items():
            if not isinstance(city, str) or not city.strip():
                continue
            parsed = _keyword_start_value(value)
            if parsed is None or (limit is not None and parsed >= limit):
                continue
            cleaned[city.strip()] = parsed
        search["keyword_start"] = cleaned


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


def _validate_ai_base_url(config: dict[str, Any]) -> None:
    """Fail fast when ai.base_url is not a string.

    A hand-edited mapping/list/number used to pass loading untouched and
    crash downstream on ``base_url.rstrip("/")`` with an AttributeError far
    from the cause. ``None`` (YAML ``base_url:``) and ``""`` stay valid and
    keep the existing env/preset fallback.
    """
    base_url = config.get("ai", {}).get("base_url")
    if base_url is not None and not isinstance(base_url, str):
        raise ValueError("AI Base URL 必须是字符串（服务地址），请检查 ai.base_url 配置。")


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
