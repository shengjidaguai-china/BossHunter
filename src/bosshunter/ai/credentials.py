"""Credential helpers for AI providers."""

import hashlib
import os
import re
import threading
from functools import partial

import httpx

from bosshunter.ai.reasoning import TASKS, Effort, map_effort, record_effort, resolve_effort
from bosshunter.config import AI_SERVICE_PRESETS

_MODEL_RESOLVE_CACHE: dict[tuple[str, str, str], str] = {}
# (base_url, model, credential fingerprint) combinations whose gateway rejected the
# probing ``thinking`` parameter. Only ``auto`` mode consults it, so an explicit
# ``disabled``/``enabled`` choice is never silently skipped (issue #316).
_THINKING_REJECTED_CACHE: set[tuple[str, str, str]] = set()
_THINKING_REJECTED_CACHE_LOCK = threading.Lock()
_THINKING_REJECTED_CACHE_MAX = 256
_THINKING_MODES = {"auto", "disabled", "enabled", "off"}


def _ambient_proxy_vars() -> bool:
    """Return true when process-level proxy settings could affect AI calls."""
    return any(os.environ.get(name) for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"))


class AIRequestError(RuntimeError):
    """Normalized AI request failure without exposing credentials or raw payloads."""

    def __init__(self, kind: str, user_message: str, status_code: int | None = None):
        super().__init__(user_message)
        self.kind = kind
        self.user_message = user_message
        self.status_code = status_code

    # kind/status_code 不进 __str__ 的话，raise 链下游只能拿到兜底文案，
    # UI 永远分不清是限流、鉴权还是额度问题（issue #101）。
    def __str__(self) -> str:
        suffix = f" ({self.kind}" + (f", status={self.status_code}" if self.status_code else "") + ")"
        return self.user_message + suffix

    def __repr__(self) -> str:
        return (
            f"AIRequestError(kind={self.kind!r}, status_code={self.status_code!r}, "
            f"user_message={self.user_message!r})"
        )


def _extract_text_content(value: object) -> str | None:
    """Normalize provider text blocks without treating reasoning as final output."""
    if isinstance(value, str):
        text = value.strip()
        # Some compatible providers put reasoning before the final answer in
        # a leading <think> block instead of a separate reasoning_content field.
        while text.lower().startswith("<think>"):
            closing = re.search(r"</think>", text, flags=re.IGNORECASE)
            if closing is None:
                return None
            text = text[closing.end():].strip()
        return text or None

    if isinstance(value, (list, tuple)):
        parts = [_extract_text_content(item) for item in value]
        text = "\n".join(part for part in parts if part)
        return text.strip() or None

    if isinstance(value, dict):
        block_type = str(value.get("type") or "").lower()
        if block_type in {"thinking", "reasoning", "analysis"}:
            return None
        for key in ("text", "content", "output_text"):
            if key in value:
                text = _extract_text_content(value.get(key))
                if text:
                    return text
        return None

    block_type = str(getattr(value, "type", "") or "").lower()
    if block_type in {"thinking", "reasoning", "analysis"}:
        return None
    for key in ("text", "content", "output_text"):
        if hasattr(value, key):
            text = _extract_text_content(getattr(value, key))
            if text:
                return text
    return None


def _response_error_detail(response: object | None, *, include_param: bool = False) -> str:
    if response is None:
        return ""
    try:
        payload = response.json()
    except Exception:
        return ""
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error", payload)
    if isinstance(error, dict):
        keys = ("code", "type", "message")
        # Only use parameter names for compatibility checks. For example,
        # "budget_tokens" alone must not trigger the billing/quota classifier.
        if include_param and isinstance(error.get("param"), str):
            keys += ("param",)
        return " ".join(str(error.get(key) or "") for key in keys).strip()
    return str(error or "")


def normalize_ai_error(exc: Exception, response: object | None = None) -> AIRequestError:
    """Classify provider errors into actionable, credential-safe categories."""
    if isinstance(exc, AIRequestError):
        return exc

    resolved_response = response if response is not None else getattr(exc, "response", None)
    status_code = getattr(exc, "status_code", None) or getattr(resolved_response, "status_code", None)
    raw = f"{type(exc).__name__} {exc} {_response_error_detail(resolved_response)}".lower()

    output_limit_markers = (
        "max_tokens",
        "max completion tokens",
        "maximum output tokens",
        "tokens to sample",
    )
    context_markers = (
        "context_length",
        "context length",
        "maximum context",
        "max context",
        "input tokens",
        "prompt tokens",
        "too many tokens",
        "prompt is too long",
        "request too large",
        "上下文",
        "输入过长",
    )
    quota_markers = (
        "insufficient_quota",
        "quota exceeded",
        "token quota",
        "billing",
        "balance",
        "credit",
        "budget",
        "overdue",
        "payment required",
        "余额不足",
        "额度不足",
    )
    rate_markers = (
        "rate limit",
        "too many requests",
        "requests per minute",
        "tokens per minute",
        " tpm",
        " rpm",
        "限流",
        "频率限制",
    )
    reasoning_exhausted_markers = (
        # Gateways such as WorkBuddy return 502 when the model spends the
        # entire completion budget on reasoning and leaves no answer text.
        "spent on reasoning",
        "empty reply",
        "answered nothing",
        "ask for less reasoning",
        "用于推理",
        "推理耗尽",
    )

    # 判定顺序：明确的 401/403 状态最先归为鉴权——错误体关键词只是启发式，401+「额度」类
    # 混排错误体不应误导恢复建议。其后额度/限流先于上下文：真实错误体常混排多种提示（如
    # "余额不足，请减少输入过长内容"），先查 context marker 会把额度问题误报成上下文超限
    # （issue #101）。quota marker 仍优先于 429 状态码：OpenAI 的 insufficient_quota 实际就配 429 返回。
    if status_code in {401, 403}:
        return AIRequestError("auth", "AI API Key 无效或当前模型没有访问权限", status_code)
    if status_code == 402 or any(marker in raw for marker in quota_markers):
        return AIRequestError("token_quota", "AI Token 额度或账户余额不足", status_code)
    if status_code == 429 or any(marker in raw for marker in rate_markers):
        return AIRequestError("rate_limit", "AI 服务触发请求或 Token 频率限制", status_code)
    if any(marker in raw for marker in context_markers):
        return AIRequestError("context_limit", "请求内容超过当前模型的上下文限制", status_code)
    if any(marker in raw for marker in reasoning_exhausted_markers):
        return AIRequestError(
            "reasoning_exhausted",
            "模型把输出预算全部用于推理，未返回正文；请关闭推理或增大输出 Token 上限",
            status_code,
        )
    if any(marker in raw for marker in output_limit_markers):
        return AIRequestError("output_limit", "当前模型不接受设置的输出 Token 上限", status_code)
    if isinstance(exc, httpx.InvalidURL):
        return AIRequestError("invalid_url", "AI 接口地址无效", status_code)
    if isinstance(exc, httpx.RequestError):
        return AIRequestError("network", "AI 服务连接失败或超时", status_code)
    return AIRequestError("request_failed", "AI 服务请求失败", status_code)


def _coerce_int(value: object, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        # YAML .inf/-.inf parse to float infinity; int() raises OverflowError,
        # which must fall back to the default like other malformed values.
        parsed = default
    return max(minimum, min(parsed, maximum))


def _coerce_timeout(value: object, default: float = 60.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        # A huge YAML integer literal (e.g. timeout_seconds: 999...9) parses
        # to an int too large for float(); fall back like other bad values.
        parsed = default
    return max(5.0, min(parsed, 600.0))


def resolve_thinking_options(
    config: dict,
    purpose: str | None = None,
    *,
    default_mode: str = "off",
) -> tuple[str, int]:
    """Resolve protocol-agnostic thinking settings for one AI task."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    mode_key = f"{purpose}_thinking_mode" if purpose else ""
    budget_key = f"{purpose}_thinking_budget" if purpose else ""
    family_mode = ai_cfg.get("greeting_thinking_mode") if purpose == "greeting_review" else None
    family_budget = ai_cfg.get("greeting_thinking_budget") if purpose == "greeting_review" else None
    mode = str(
        (ai_cfg.get(mode_key) if mode_key else None)
        or family_mode
        or ai_cfg.get("thinking")
        or default_mode
    ).strip().lower()
    if mode == "default":
        mode = "off"
    if mode not in _THINKING_MODES:
        mode = "auto"
    budget = _coerce_int(
        (ai_cfg.get(budget_key) if budget_key else None)
        or family_budget
        or ai_cfg.get("thinking_budget")
        or 2048,
        2048,
        1024,
        32768,
    )
    return mode, budget


def validate_reasoning_config(config: dict) -> None:
    """Check the dashboard draft locally, without probing an endpoint or recording a request."""
    ai = config.get("ai", {})
    model = str(ai.get("model") or "").strip()
    for purpose in (None, *TASKS):
        level = resolve_effort(ai, purpose)
        if level:
            mode, _ = resolve_thinking_options(config, purpose, default_mode="auto")
            map_effort(get_ai_provider(config), model, mode, level)


def _request_options(config: dict, purpose: str | None, model: str) -> tuple[str, int, str | None, Effort | None]:
    try:
        level = resolve_effort(config.get("ai", {}), purpose)
    except ValueError as exc:
        raise AIRequestError("invalid_config", str(exc)) from None
    mode, budget = resolve_thinking_options(config, purpose, default_mode="auto" if level else "off")
    try:
        return mode, budget, level, map_effort(get_ai_provider(config), model, mode, level)
    except ValueError as exc:
        record_effort(purpose, model, mode, level, None, status="unsupported")
        raise AIRequestError("unsupported_effort", str(exc)) from None


def _effort_failure(exc: Exception, response: object, effort: Effort) -> AIRequestError:
    if response is None:
        response = getattr(exc, "response", None)
    status = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
    detail = f"{exc} {_response_error_detail(response, include_param=True)}".lower()
    if status in (400, 422) and any(key in detail for key in ("effort", "output_config", "thinking")):
        return AIRequestError(
            "unsupported_effort",
            f"接口拒绝推理设置 {effort.parameter}={effort.value}，未降级重试。请更换强度或选择不指定。",
            status,
        )
    return normalize_ai_error(exc, response)


def _no_text_error(output_truncated: bool, compatibility_error: Exception | None) -> AIRequestError:
    """Report the final outcome after exhausting all compatible strategies."""
    if output_truncated:
        return AIRequestError("output_truncated", "AI 返回内容因输出 Token 上限被截断")
    if compatibility_error is not None:
        return normalize_ai_error(compatibility_error)
    return AIRequestError("empty_response", "AI 服务没有返回文本内容，可能只返回了思考过程")


def _thinking_strategies(
    mode: str,
    budget: int,
    max_tokens: int,
) -> list[tuple[dict, int]]:
    """Return Anthropic request strategies without hiding non-compatibility errors."""
    expanded_tokens = max(max_tokens, budget + 1024)
    if mode == "disabled":
        strategies = [({"thinking": {"type": "disabled"}}, max_tokens)]
        if expanded_tokens != max_tokens:
            strategies.append(({"thinking": {"type": "disabled"}}, expanded_tokens))
        return strategies
    if mode == "enabled":
        return [
            (
                {"thinking": {"type": "enabled", "budget_tokens": budget}},
                expanded_tokens,
            )
        ]
    if mode == "auto":
        strategies = [({"thinking": {"type": "disabled"}}, max_tokens)]
        if expanded_tokens != max_tokens:
            strategies.append(({"thinking": {"type": "disabled"}}, expanded_tokens))
        strategies.append(({}, expanded_tokens))
        return strategies
    strategies = [({}, max_tokens)]
    if expanded_tokens != max_tokens:
        strategies.append(({}, expanded_tokens))
    return strategies


def _openai_thinking_strategies(
    mode: str,
    budget: int,
    max_tokens: int,
) -> list[tuple[dict, int]]:
    """Return OpenAI-compatible strategies for providers with default reasoning."""
    expanded_tokens = max(max_tokens, budget + 1024)
    if mode == "enabled":
        # Compatible providers generally enable reasoning by default and do not
        # consistently accept Anthropic's explicit enabled parameter.
        return [({}, expanded_tokens)]
    if mode == "disabled":
        # OpenAI-compatible gateways generally ignore Anthropic's `thinking`
        # field. Also ask for `reasoning_effort=none`; otherwise a reasoning
        # model can spend the whole output budget before answering and the
        # gateway returns an empty reply (WorkBuddy 502).
        disabled_overrides = {
            "thinking": {"type": "disabled"},
            "reasoning_effort": "none",
        }
        strategies = [(dict(disabled_overrides), max_tokens)]
        if expanded_tokens != max_tokens:
            strategies.append((dict(disabled_overrides), expanded_tokens))
        # A gateway may reject either optional parameter; keep a plain request
        # as the last resort instead of failing the whole scoring batch.
        strategies.append(({}, max_tokens))
        if expanded_tokens != max_tokens:
            strategies.append(({}, expanded_tokens))
        return strategies
    if mode == "auto":
        strategies = [({"thinking": {"type": "disabled"}}, max_tokens)]
        if expanded_tokens != max_tokens:
            strategies.append(({"thinking": {"type": "disabled"}}, expanded_tokens))
        strategies.append(({}, expanded_tokens))
        return strategies
    strategies = [({}, max_tokens)]
    if expanded_tokens != max_tokens:
        strategies.append(({}, expanded_tokens))
    return strategies


def _is_thinking_compatibility_error(exc: Exception, response: object | None = None) -> bool:
    resolved_response = response if response is not None else getattr(exc, "response", None)
    status_code = getattr(exc, "status_code", None) or getattr(resolved_response, "status_code", None)
    if status_code not in {400, 404, 422}:
        return False
    raw = f"{exc} {_response_error_detail(resolved_response, include_param=True)}".lower()
    parameter_markers = (
        "thinking",
        "budget_tokens",
        # Some gateways translate thinking=disabled into reasoning_effort=none.
        # Models that require reasoning reject that value instead of "thinking".
        "reasoning_effort",
        "reasoning effort",
        "unknown field",
        "unknown parameter",
        "extra inputs",
        "not permitted",
        "unsupported parameter",
        "unrecognized",
    )
    return any(marker in raw for marker in parameter_markers)


def get_anthropic_api_key(config: dict) -> str | None:
    """Resolve the Anthropic API key from config first, then env as fallback."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    return (
        ai_cfg.get("api_key")
        or ai_cfg.get("auth_token")
        or os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("ANTHROPIC_AUTH_TOKEN")
    )


def get_ai_service(config: dict) -> str:
    """Return the configured user-facing AI service, preserving legacy configs."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    service = str(ai_cfg.get("service") or "").strip()
    if service in AI_SERVICE_PRESETS:
        return service
    return "custom" if ai_cfg.get("provider") == "openai_compatible" else "anthropic"


def get_ai_provider(config: dict) -> str:
    service = get_ai_service(config)
    if service == "custom":
        return config.get("ai", {}).get("provider") or "openai_compatible"
    return AI_SERVICE_PRESETS[service]["provider"]


def ai_uses_no_auth(config: dict) -> bool:
    """Explicit keyless mode must never inherit ambient API credentials."""
    preset = AI_SERVICE_PRESETS[get_ai_service(config)]
    return (get_ai_provider(config) == "openai_compatible"
            and config.get("ai", {}).get("auth_mode", preset["auth_mode"]) == "none")


def _key_env_names(config: dict) -> tuple[str, ...]:
    service = get_ai_service(config)
    legacy = {
        "deepseek": ("DEEPSEEK_API_KEY", "OPENAI_API_KEY"),
        "doubao": ("ARK_API_KEY", "OPENAI_API_KEY"),
        "custom": ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"),
        "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"),
    }
    if service == "custom" and get_ai_provider(config) == "anthropic":
        return legacy["anthropic"]
    name = AI_SERVICE_PRESETS[service]["key_env"]
    return legacy.get(service, (name,) if name else ())


def _base_url_env_names(config: dict) -> tuple[str, ...]:
    service = get_ai_service(config)
    legacy = {
        "deepseek": ("DEEPSEEK_BASE_URL", "OPENAI_BASE_URL"),
        "doubao": ("ARK_BASE_URL", "OPENAI_BASE_URL"),
        "custom": ("OPENAI_BASE_URL", "ANTHROPIC_BASE_URL"),
        "anthropic": ("ANTHROPIC_BASE_URL",),
    }
    if service == "custom" and get_ai_provider(config) == "anthropic":
        return legacy["anthropic"]
    key_env = AI_SERVICE_PRESETS[service]["key_env"]
    return legacy.get(service, (key_env.replace("_API_KEY", "_BASE_URL"),) if key_env else ())


def get_ai_api_key(config: dict) -> str | None:
    """Resolve a standard API key from config first, then env, without exposing its value."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    service = get_ai_service(config)
    if service in {"codex_cli", "claude_cli"} or ai_uses_no_auth(config):
        return None
    if get_ai_provider(config) == "anthropic":
        return get_anthropic_api_key(config)
    return (ai_cfg.get("api_key") or ai_cfg.get("auth_token")
            or next((os.environ[name] for name in _key_env_names(config) if os.environ.get(name)), None))


def get_ai_key_source(config: dict) -> str | None:
    """Return only the credential source name, never the credential value."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    if get_ai_service(config) in {"codex_cli", "claude_cli"} or ai_uses_no_auth(config):
        return None
    if ai_cfg.get("api_key"):
        return "本地配置"
    if ai_cfg.get("auth_token"):
        return "本地配置（Auth Token）"
    for env_name in _key_env_names(config):
        if os.environ.get(env_name):
            return env_name
    return None


def get_ai_base_url(config: dict) -> str | None:
    """Resolve the service-specific API base URL from config first, then env, then preset."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    service = get_ai_service(config)
    if service in {"codex_cli", "claude_cli"}:
        return None
    return (ai_cfg.get("base_url")
            or next((os.environ[name] for name in _base_url_env_names(config) if os.environ.get(name)), None)
            or AI_SERVICE_PRESETS[service]["base_url"] or None)


# Only non-secret routing hints belong here. Credentials stay with the client.
_RESERVED_HEADERS = frozenset({
    "authorization", "proxy-authorization", "cookie", "set-cookie", "content-type",
    "content-length", "host", "x-api-key", "anthropic-version", "transfer-encoding",
    "connection", "upgrade", "te", "trailer", "proxy-connection", "keep-alive",
})


def get_ai_extra_headers(config: dict) -> dict[str, str]:
    """Never carry a gateway's identifiers to another provider or URL."""
    ai = config.get("ai") if isinstance(config, dict) else None
    if not isinstance(ai, dict):
        return {}
    service = get_ai_service(config)
    endpoint = str(get_ai_base_url(config) or "").strip().rstrip("/")
    preset = AI_SERVICE_PRESETS[service]
    if not endpoint or preset["provider"] == "local_cli":
        return {}
    sources = []
    if endpoint == str(preset.get("base_url") or "").rstrip("/"):
        sources.append(preset.get("required_headers"))
    scope = ai.get("extra_headers_for")
    if (isinstance(scope, dict) and scope.get("service") == service
            and str(scope.get("base_url") or "").strip().rstrip("/") == endpoint):
        sources.append(ai.get("extra_headers"))
    headers = {}
    for source in sources:
        if not isinstance(source, dict):
            continue
        for name, value in source.items():
            if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
                continue
            key = name.lower()
            if key in _RESERVED_HEADERS or not isinstance(value, str):
                continue
            if value.strip() and value.isascii() and value.isprintable():
                headers[key] = value.strip()
    return headers


def get_ai_base_url_source(config: dict) -> str | None:
    """Return only the base URL source name, consistent with get_ai_base_url resolution."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    if get_ai_service(config) in {"codex_cli", "claude_cli"}:
        return None
    if ai_cfg.get("base_url"):
        return "本地配置"
    service = get_ai_service(config)
    for env_name in _base_url_env_names(config):
        if os.environ.get(env_name):
            return env_name
    if AI_SERVICE_PRESETS[service]["base_url"]:
        return "服务商预设"
    return None


def list_ai_models(config: dict) -> list[str]:
    """Fetch model IDs without sending prompts or exposing provider error bodies."""
    if get_ai_service(config) in {"codex_cli", "claude_cli"}:
        raise AIRequestError("unsupported", "本机 AI 使用工具默认模型，或手动填写该工具支持的模型 ID")
    anthropic = get_ai_provider(config) == "anthropic"
    base = (get_ai_base_url(config) or ("https://api.anthropic.com" if anthropic else "")).strip().rstrip("/")
    try:
        url = httpx.URL(base)
        if url.scheme not in {"http", "https"} or not url.host or url.userinfo or url.query or url.fragment:
            raise ValueError
    except (httpx.InvalidURL, ValueError):
        raise AIRequestError("invalid_url", "请填写有效的 Base URL（http:// 或 https://，不含查询参数）") from None
    key = get_ai_api_key(config)
    if not key and not ai_uses_no_auth(config):
        raise AIRequestError("auth", "请先填写 API Key，再获取模型列表")

    # 认证头最后写入：即便 _RESERVED_HEADERS 过滤被绕过，配置也无法遮蔽真实凭证。
    extra_headers = get_ai_extra_headers(config)
    if anthropic:
        kwargs = build_anthropic_client_kwargs(config)
        headers = {**extra_headers, "anthropic-version": "2023-06-01"}
        if kwargs.get("auth_token"):
            headers["Authorization"] = f"Bearer {kwargs['auth_token']}"
        else:
            headers["x-api-key"] = key
    else:
        headers = dict(extra_headers)
        if key:
            headers["Authorization"] = f"Bearer {key}"
    endpoint = f"{base}/models"
    if anthropic and not base.endswith("/v1"):
        endpoint = f"{base}/v1/models"
    params = {"limit": 1000} if anthropic else {}
    models: set[str] = set()
    cursors: set[str] = set()
    # Bound pagination: a misbehaving gateway that always returns has_more
    # with a fresh cursor would otherwise loop (and request) forever. At
    # limit=1000 per page, 20 pages is far beyond any real model list.
    max_pages = 20
    for _page in range(max_pages):
        try:
            result = httpx.get(endpoint, headers=headers, params=params, timeout=15, trust_env=False, follow_redirects=False)
            # Some compatible services expose /v1/models at an unversioned base.
            if result.status_code == 404 and not url.path.rstrip("/") and not anthropic:
                endpoint = f"{base}/v1/models"
                result = httpx.get(endpoint, headers=headers, timeout=15, trust_env=False, follow_redirects=False)
            result.raise_for_status()
            payload = result.json()
        except ValueError:
            raise AIRequestError("invalid_response", "接口未返回有效的模型列表，请检查 Base URL 或手动填写模型 ID") from None
        except Exception as exc:
            if getattr(getattr(exc, "response", None), "status_code", None) in {404, 405}:
                raise AIRequestError("unsupported", "该地址不支持获取模型列表，请检查 Base URL 或手动填写模型 ID") from None
            raise normalize_ai_error(exc) from None
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise AIRequestError("invalid_response", "接口返回的模型列表格式不正确，可手动填写模型 ID")
        models.update(
            item["id"].strip() for item in payload["data"]
            if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip()
        )
        if not anthropic or not payload.get("has_more"):
            return sorted(models)
        cursor = payload.get("last_id")
        if not isinstance(cursor, str) or not cursor or cursor in cursors:
            raise AIRequestError("invalid_response", "模型列表分页信息无效，可手动填写模型 ID")
        cursors.add(cursor)
        params["after_id"] = cursor
    raise AIRequestError("invalid_response", "模型列表分页过多，可手动填写模型 ID")


def build_anthropic_client_kwargs(config: dict) -> dict:
    """Build Anthropic SDK client kwargs from config first, then env."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    # api_key/auth_token 是一对凭证：config 任一非空就整体不读 env，避免混用两个来源。
    api_key = ai_cfg.get("api_key")
    auth_token = ai_cfg.get("auth_token")
    if not api_key and not auth_token:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        auth_token = os.environ.get("ANTHROPIC_AUTH_TOKEN")

    kwargs = {}
    if api_key:
        kwargs["api_key"] = api_key
    if auth_token:
        kwargs["auth_token"] = auth_token

    base_url = get_ai_base_url(config)
    if base_url:
        kwargs["base_url"] = base_url

    extra_headers = get_ai_extra_headers(config)
    if extra_headers:
        kwargs["default_headers"] = extra_headers

    if _ambient_proxy_vars():
        # The SDK's transport can be httpx or httpx2 depending on its version.
        try:
            from anthropic import DefaultHttpxClient
        except ImportError:
            DefaultHttpxClient = httpx.Client
        kwargs["http_client"] = DefaultHttpxClient(trust_env=False)

    return kwargs


def resolve_anthropic_model(model: str, config: dict) -> str:
    """Resolve configured model name against compatible API model IDs when needed."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    base_url = get_ai_base_url(config)
    if not base_url:
        return model

    if ai_cfg.get("api_key") or ai_cfg.get("auth_token"):
        auth_token = ai_cfg.get("auth_token")
        api_key = ai_cfg.get("api_key")
    else:
        auth_token = os.environ.get("ANTHROPIC_AUTH_TOKEN")
        api_key = os.environ.get("ANTHROPIC_API_KEY")
    cache_key = (base_url.rstrip("/"), model, _credential_fingerprint(auth_token or api_key or ""))
    if cache_key in _MODEL_RESOLVE_CACHE:
        return _MODEL_RESOLVE_CACHE[cache_key]

    headers = {}
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"
    elif api_key:
        headers["x-api-key"] = api_key

    try:
        response = httpx.get(
            f"{base_url.rstrip('/')}/models" if base_url.rstrip('/').endswith('/v1') else f"{base_url.rstrip('/')}/v1/models",
            headers=headers,
            timeout=10,
            trust_env=False,
        )
        response.raise_for_status()
        model_ids = [item.get("id", "") for item in response.json().get("data", [])]
    except Exception:
        _MODEL_RESOLVE_CACHE[cache_key] = model
        return model

    resolved = _match_model_name(model, model_ids) or model
    _MODEL_RESOLVE_CACHE[cache_key] = resolved
    return resolved


def call_anthropic_text(
    prompt: str,
    config: dict,
    max_tokens: int,
    *,
    timeout: float | None = None,
    purpose: str | None = None,
) -> str | None:
    """Call Anthropic-compatible Messages API and return the first text block."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    if get_ai_service(config) in {"codex_cli", "claude_cli"}:
        from bosshunter.ai.local_cli import call_local_text
        _request_options(config, purpose, str(ai_cfg.get("model") or ""))
        return call_local_text(prompt, config, timeout=timeout)
    if get_ai_provider(config) == "openai_compatible":
        return call_openai_compatible_text(
            prompt,
            config,
            max_tokens,
            timeout=timeout,
            purpose=purpose,
        )

    try:
        import anthropic
    except ImportError:
        return None

    if not get_anthropic_api_key(config):
        return None

    model = resolve_anthropic_model(ai_cfg.get("model", "claude-sonnet-4-6"), config)
    mode, budget, level, effort = _request_options(config, purpose, model)
    client = anthropic.Anthropic(**build_anthropic_client_kwargs(config))
    strategies = [(effort.overrides(), max_tokens)] if effort else _thinking_strategies(mode, budget, max_tokens)
    record = partial(record_effort, purpose, model, mode, level, effort)
    fallback = False
    thinking_rejected = False
    compatibility_error: Exception | None = None
    output_truncated = False
    for overrides, token_limit in strategies:
        if thinking_rejected and "thinking" in overrides:
            continue
        fallback = mode == "auto" and not effort and "thinking" not in overrides
        request_kwargs = {
            "model": model,
            "max_tokens": token_limit,
            "messages": [{"role": "user", "content": prompt}],
            **overrides,
        }
        if timeout is not None:
            request_kwargs["timeout"] = _coerce_timeout(timeout)
        try:
            response = client.messages.create(**request_kwargs)
        except Exception as exc:
            if not effort and _is_thinking_compatibility_error(exc):
                thinking_rejected = True
                compatibility_error = exc
                continue
            error = _effort_failure(exc, None, effort) if effort else normalize_ai_error(exc)
            record(fallback=fallback, status=error.kind)
            if effort:
                raise error from None
            raise error from exc
        if getattr(response, "stop_reason", None) == "max_tokens":
            output_truncated = True
            continue
        text = _extract_text_content(getattr(response, "content", None))
        if text:
            record(fallback=fallback)
            return text
    error = _no_text_error(output_truncated, compatibility_error)
    record(fallback=fallback, status=error.kind)
    raise error from None


def call_openai_compatible_text(
    prompt: str,
    config: dict,
    max_tokens: int,
    *,
    timeout: float | None = None,
    purpose: str | None = None,
) -> str | None:
    """Call an OpenAI-compatible chat completions endpoint."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    api_key = get_ai_api_key(config)
    base_url = get_ai_base_url(config)
    model = get_openai_compatible_model(config)
    if _should_resolve_openai_model(model, config):
        model = resolve_openai_model(model, config)
    if (not api_key and not ai_uses_no_auth(config)) or not base_url:
        return None

    mode, budget, level, effort = _request_options(config, purpose, model)
    strategies = [(effort.overrides(), max_tokens)] if effort else _openai_thinking_strategies(mode, budget, max_tokens)
    record = partial(record_effort, purpose, model, mode, level, effort)
    fallback = False
    request_timeout = _coerce_timeout(timeout if timeout is not None else ai_cfg.get("timeout_seconds", 60))
    thinking_cache_key = (base_url.rstrip("/"), model, _credential_fingerprint(api_key or ""))
    with _THINKING_REJECTED_CACHE_LOCK:
        thinking_cached = effort is None and mode == "auto" and thinking_cache_key in _THINKING_REJECTED_CACHE
    thinking_rejected = thinking_cached
    compatibility_error: Exception | None = None
    output_truncated = False
    token_field = ai_cfg.get("token_limit_field") or AI_SERVICE_PRESETS[get_ai_service(config)]["token_limit_field"]
    if token_field not in {"max_tokens", "max_completion_tokens"}:
        record(status="invalid_config")
        raise AIRequestError("invalid_config", "请选择有效的输出 Token 参数")
    for overrides, token_limit in strategies:
        if thinking_rejected and ("thinking" in overrides or "reasoning_effort" in overrides):
            continue
        fallback = mode == "auto" and not effort and "thinking" not in overrides
        response = None
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            token_field: token_limit,
            **overrides,
        }
        if token_field == "max_tokens" and not effort:
            payload["temperature"] = 0.2
        try:
            response = httpx.post(
                f"{base_url.rstrip('/')}/chat/completions",
                headers={
                    "Content-Type": "application/json",
                    **get_ai_extra_headers(config),
                    **({"Authorization": f"Bearer {api_key}"} if api_key else {}),
                },
                json=payload,
                timeout=request_timeout,
                trust_env=False,
            )
            response.raise_for_status()
        except Exception as exc:
            if not effort and _is_thinking_compatibility_error(exc, response):
                if thinking_cached:
                    # The remembered fallback no longer works; probe again next time.
                    with _THINKING_REJECTED_CACHE_LOCK:
                        _THINKING_REJECTED_CACHE.discard(thinking_cache_key)
                    thinking_cached = False
                thinking_rejected = True
                compatibility_error = exc
                continue
            error = _effort_failure(exc, response, effort) if effort else normalize_ai_error(exc, response)
            record(fallback=fallback, status=error.kind)
            if effort:
                raise error from None
            raise error from exc

        # A gateway can answer 200 with an HTML error page or a malformed
        # payload; surface that as a typed AI error instead of leaking a raw
        # JSONDecodeError/KeyError that aborts the whole calling batch.
        try:
            payload_data = response.json()
        except ValueError:
            record(fallback=fallback, status="invalid_response")
            raise AIRequestError(
                "invalid_response", "AI 接口未返回有效的 JSON，请检查 Base URL 或服务状态"
            ) from None
        choices = payload_data.get("choices", []) if isinstance(payload_data, dict) else None
        if not isinstance(choices, list):
            record(fallback=fallback, status="invalid_response")
            raise AIRequestError(
                "invalid_response", "AI 接口返回的数据格式不正确，请检查 Base URL 或服务状态"
            )
        if not choices:
            text = _extract_text_content(payload_data.get("output_text"))
        else:
            choice = choices[0] if isinstance(choices[0], dict) else {}
            if choice.get("finish_reason") in {"length", "max_tokens"}:
                output_truncated = True
                continue
            message = choice.get("message", {})
            content = message.get("content") if isinstance(message, dict) else None
            text = _extract_text_content(content) or _extract_text_content(choice.get("text"))
        if text:
            # Only cache a rejected probe after a usable fallback response.
            if fallback and thinking_rejected and not thinking_cached:
                with _THINKING_REJECTED_CACHE_LOCK:
                    if len(_THINKING_REJECTED_CACHE) >= _THINKING_REJECTED_CACHE_MAX:
                        _THINKING_REJECTED_CACHE.clear()
                    _THINKING_REJECTED_CACHE.add(thinking_cache_key)
            record(fallback=fallback)
            return text
    error = _no_text_error(output_truncated, compatibility_error)
    record(fallback=fallback, status=error.kind)
    raise error from None


def get_openai_compatible_model(config: dict) -> str:
    """Return the API model ID, normalizing only DeepSeek's case-sensitive IDs."""
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    model = str(ai_cfg.get("model") or "").strip()
    return model.lower() if get_ai_service(config) == "deepseek" else model


def _should_resolve_openai_model(model: str, config: dict) -> bool:
    ai_cfg = config.get("ai", {}) if isinstance(config, dict) else {}
    if ai_cfg.get("resolve_model_aliases") is False:
        return False
    service = get_ai_service(config)
    return service == "deepseek" and bool(re.match(r"^v\d", model.strip().lower()))


def resolve_openai_model(model: str, config: dict) -> str:
    """Resolve an OpenAI-compatible shorthand against the provider's model list."""
    base_url = get_ai_base_url(config)
    api_key = get_ai_api_key(config)
    if not model or not base_url or not api_key:
        return model

    base = base_url.rstrip("/")
    cache_key = (base, model, _credential_fingerprint(api_key))
    if cache_key in _MODEL_RESOLVE_CACHE:
        return _MODEL_RESOLVE_CACHE[cache_key]

    urls = [f"{base}/models"]
    if not base.endswith("/v1"):
        urls.append(f"{base}/v1/models")

    resolved = model
    headers = {"Authorization": f"Bearer {api_key}"}
    for url in urls:
        try:
            response = httpx.get(url, headers=headers, timeout=10, trust_env=False)
            response.raise_for_status()
            payload = response.json()
            model_ids = [
                str(item.get("id") or "")
                for item in payload.get("data", [])
                if isinstance(item, dict)
            ]
        except Exception:
            continue
        resolved = _match_model_name(model, model_ids) or model
        break

    _MODEL_RESOLVE_CACHE[cache_key] = resolved
    return resolved


def _match_model_name(requested: str, available: list[str]) -> str | None:
    if requested in available:
        return requested

    requested_norm = _normalize_model_name(requested)
    for candidate in available:
        if _normalize_model_name(candidate) == requested_norm:
            return candidate

    for candidate in available:
        candidate_norm = _normalize_model_name(candidate)
        if requested_norm in candidate_norm or candidate_norm in requested_norm:
            return candidate

    requested_tokens = _model_tokens(requested)
    for candidate in available:
        if requested_tokens and requested_tokens <= _model_tokens(candidate):
            return candidate

    return None


def _credential_fingerprint(credential: str) -> str:
    return hashlib.sha256(credential.encode("utf-8")).hexdigest() if credential else ""


def _normalize_model_name(name: str) -> str:
    return re.sub(r"[\s._-]+", "", name).lower()


def _model_tokens(name: str) -> set[str]:
    return {token for token in re.split(r"[\s._-]+", name.lower()) if token}
