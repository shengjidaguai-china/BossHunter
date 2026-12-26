"""Resolve explicit reasoning preferences and retain only safe request metadata."""

import re
from dataclasses import dataclass
from threading import Lock

LEVELS = ("low", "medium", "high", "max")
TASKS = ("scoring", "greeting", "greeting_review")
_latest: dict[str, dict] = {}
_lock = Lock()


def validate_effort_settings(ai: dict) -> None:
    for key in ("reasoning_effort", *(f"{task}_reasoning_effort" for task in TASKS)):
        allowed = ("default", *LEVELS)
        if key != "reasoning_effort":
            allowed += ("inherit",)
        if key in ai and ai[key] not in allowed:
            raise ValueError(f"ai.{key} 请选择 " + " / ".join(allowed))


def resolve_effort(ai: dict, purpose: str | None) -> str | None:
    """An explicit task default suppresses inheritance, including for review."""
    validate_effort_settings(ai)
    if purpose in TASKS:
        level = ai.get(f"{purpose}_reasoning_effort", "inherit")
        if level != "inherit":
            return None if level == "default" else level
    level = ai.get("reasoning_effort", "default")
    return None if level == "default" else level


@dataclass(frozen=True)
class Effort:
    parameter: str
    value: str

    def overrides(self) -> dict:
        if self.parameter == "output_config.effort":
            # extra_body also works with SDK versions predating output_config.
            return {"extra_body": {"output_config": {"effort": self.value}, "thinking": {"type": "adaptive"}}}
        return {"reasoning_effort": self.value}


def map_effort(provider: str, model: str, mode: str, level: str | None) -> Effort | None:
    if not level:
        return None
    if provider == "local_cli":
        raise ValueError("本机 AI 工具不支持在工作台指定思考强度，请改为不指定。")
    if mode in ("disabled", "off"):
        raise ValueError("指定思考强度时，请将 Thinking 模式改为自动兼容或强制开启。")
    name = model.lower().rsplit("/", 1)[-1]
    if provider == "anthropic":
        if not re.fullmatch(r"claude-(?:opus|sonnet)-4-6(?:-\d{8})?", name):
            raise ValueError("当前仅为 Claude Opus / Sonnet 4.6 适配了思考强度，其他 Anthropic 模型请选不指定。")
        return Effort("output_config.effort", level)
    if name.startswith(("gpt-4", "gpt-3.5", "o1-mini", "o1-preview", "deepseek-chat")):
        raise ValueError("当前模型未适配思考强度，请改为不指定或更换推理模型。")
    if re.fullmatch(r"deepseek-v4(?:\.\d+)?-(?:pro|flash)", name):
        # DeepSeek maps medium to high. Expose the actual wire value.
        return Effort("reasoning_effort", "high" if level == "medium" else level)
    if level == "max":
        if re.fullmatch(r"gpt-5\.2(?:-\d{4}-\d{2}-\d{2})?", name):
            return Effort("reasoning_effort", "xhigh")
        raise ValueError("当前模型未适配 max，请选择 low、medium、high 或不指定。")
    return Effort("reasoning_effort", level)


def record_effort(purpose: str | None, model: str, mode: str, requested: str | None,
                  effort: Effort | None, *, fallback: bool = False, status: str = "unconfirmed") -> None:
    """One snapshot per task in this process. Never retain prompts, headers or error bodies."""
    task = purpose if purpose in TASKS else "other"
    safe_model = model if re.fullmatch(r"[\w./:@+-]{1,128}", model) and not model.startswith("sk-") else "未显示"
    with _lock:
        _latest[task] = {
            "task": task, "model": safe_model, "mode": mode,
            "requested": requested, "parameter": effort.parameter if effort else None,
            "value": effort.value if effort else None, "fallback": fallback, "status": status,
        }


def reasoning_diagnostics() -> list[dict]:
    with _lock:
        return [row.copy() for row in _latest.values()]
