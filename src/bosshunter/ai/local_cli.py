"""Explicitly authorized text-only adapters for locally installed AI CLIs.

Authentication stays inside each CLI. BossHunter never opens its credential files.
"""

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from bosshunter.cancellation import OperationCancelled, stop_requested

LOCAL_SERVICES = {"codex_cli": "codex", "claude_cli": "claude"}
PROBE_REPLY = "BOSSHUNTER_AI_OK"

# Only inherit what is needed to start the program and locate its own login.
# Do not forward provider credentials, endpoint overrides, proxies, cloud SDK
# settings, parent sessions, or runtime injection options such as NODE_OPTIONS.
_PROFILE_ENV = (
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME",
)
_SYSTEM_ENV = (
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR",
    "USER", "USERNAME", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TZ",
    "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
)
_CLI_HOME = {"codex_cli": "CODEX_HOME", "claude_cli": "CLAUDE_CONFIG_DIR"}


def _resolved_model(config: dict, env: dict[str, str]) -> str:
    """Honor an explicit model, or the public top-level Codex model setting.

    Read only the model line, never auth.json, OAuth tokens, caches, or keychains.
    Keep ignoring the rest of the CLI configuration (hooks and tool servers).
    """
    ai = config.get("ai", {})
    model = str(ai.get("model") or "").strip()
    if model or ai.get("service") != "codex_cli":
        return model
    codex_home = Path(env.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        with (codex_home / "config.toml").open(encoding="utf-8-sig") as source:
            for line in source:
                if line.lstrip().startswith("["):
                    break
                match = re.fullmatch(r'''\s*model\s*=\s*(?:"([^"\\\r\n]+)"|'([^'\r\n]+)')\s*(?:#.*)?''', line.rstrip("\r\n"))
                if match:
                    return (match.group(1) or match.group(2)).strip()
    except FileNotFoundError:
        pass
    except (OSError, UnicodeError):
        from bosshunter.ai.credentials import AIRequestError
        raise AIRequestError("local_config", "无法读取 Codex 的模型设置，请在 AI 设置中手动填写可用模型 ID") from None
    return ""


def _process_error(stdout: str, stderr: str):
    """Classify terminal failures, ignoring unrelated startup warnings."""
    from bosshunter.ai.credentials import AIRequestError

    terminal = [line for line in stderr.splitlines() if re.match(r"^error:", line, re.IGNORECASE)]
    detail = "\n".join(terminal) if terminal else stderr[-2000:]
    try:
        payload = json.loads(stdout)
        if isinstance(payload, dict) and payload.get("is_error"):
            detail = str(payload.get("result") or detail)
    except ValueError:
        pass
    detail = detail.lower()
    if re.search(r"unexpected argument|unknown option|unrecognized (argument|option)", detail):
        return AIRequestError("local_version", "当前 AI 工具版本不支持所需参数，请升级 CLI 后重新验证")
    if re.search(r"model.*(not supported|not found|does not exist|not available)|unsupported model", detail):
        return AIRequestError("local_model", "当前模型不受本机 AI 账号支持，请填写可用模型 ID，或清空以使用工具已配置的模型")
    if re.search(r"not logged in|please (log|sign) in|login required|401|unauthorized|invalid.api.key", detail):
        return AIRequestError("local_auth", "本机 AI 登录已失效或凭据无效，请在终端重新登录对应工具后验证")
    if re.search(r"insufficient.quota|quota.exceeded|balance|billing|429|rate.limit", detail):
        return AIRequestError("local_quota", "本机 AI 账号额度不足或被限流，请检查额度后重试")
    if re.search(r"connection.*(failed|refused|closed)|timed out|dns|error sending request", detail):
        return AIRequestError("network", "本机 AI 无法连接模型服务，请检查网络、代理或服务地址")
    return AIRequestError("local_tool", "本机 AI 调用失败，请在终端检查登录、模型权限和额度后重新验证")


def is_local_ai(config: dict) -> bool:
    return config.get("ai", {}).get("service") in LOCAL_SERVICES


def _command(config: dict) -> list[str]:
    from bosshunter.ai.credentials import AIRequestError

    tool = LOCAL_SERVICES.get(config.get("ai", {}).get("service"))
    if not tool:
        raise AIRequestError("local_tool", "请选择支持的本机 AI 工具")
    executable = None
    if tool == "codex":
        # The desktop app may ship a newer CLI than the global npm shim.
        # Use its supplied executable path, without opening any login files.
        bundled = os.environ.get("CODEX_CLI_PATH", "")
        if bundled and Path(bundled).is_absolute() and Path(bundled).is_file():
            executable = bundled
    executable = executable or shutil.which(tool)
    if not executable:
        raise AIRequestError("local_tool", f"未找到 {tool}，请安装并在终端登录后重启 BossHunter")
    path = Path(executable).resolve()
    if path.parent == Path.cwd().resolve():
        raise AIRequestError("local_tool", "请使用安装在系统 PATH 中的 AI 工具，不从当前项目目录启动")
    # Never execute npm .cmd/.bat wrappers through a shell on Windows.
    if path.suffix.lower() in {".cmd", ".bat", ".ps1"}:
        script = path.parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        node = shutil.which("node")
        if tool != "codex" or not node or not script.is_file():
            raise AIRequestError("local_tool", "当前安装方式无法安全调用，请安装原生 CLI 或标准 Codex npm 包")
        if Path(node).resolve().parent == Path.cwd().resolve():
            raise AIRequestError("local_tool", "请使用系统安装的 Node.js")
        return [str(Path(node).resolve()), str(script.resolve())]
    return [str(path)]


@dataclass(frozen=True)
class _Launch:
    """Use the same snapshot for the authorization check and Popen."""

    service: str
    command: list[str]
    model: str
    env: dict[str, str] = field(repr=False)

    def identity(self) -> str:
        files = []
        for arg in self.command:
            digest = hashlib.sha256()
            with Path(arg).open("rb") as source:
                stat = os.fstat(source.fileno())
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
            files.append([arg, stat.st_size, stat.st_mtime_ns, digest.hexdigest()])
        profile = [self.env.get(name) for name in (*_PROFILE_ENV, _CLI_HOME[self.service])]
        # Grants created before environment isolation must be verified again.
        value = ["v3", self.service, self.model, profile, files]
        return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode("utf-8")).hexdigest()


def _prepare_launch(config: dict) -> _Launch:
    command = _command(config)
    service = config["ai"]["service"]
    names = (*_SYSTEM_ENV, *_PROFILE_ENV, _CLI_HOME[service])
    env = {name: value for name in names if (value := os.environ.get(name)) is not None}
    return _Launch(service, command, _resolved_model(config, env), env)


def _authorized_launch(config: dict) -> _Launch | None:
    if not is_local_ai(config):
        return None
    grant = config.get("ai", {}).get("local_cli_grant")
    if not isinstance(grant, str) or not grant:
        return None
    try:
        if path := config.get("_local_ai_config_path"):
            from bosshunter.config import load_config
            current = load_config(Path(path))
            if (current["ai"].get("local_cli_grant") != grant
                    or current["ai"].get("service") != config["ai"].get("service")
                    or str(current["ai"].get("model") or "").strip() != str(config["ai"].get("model") or "").strip()):
                return None
        launch = _prepare_launch(config)
        return launch if grant == launch.identity() else None
    except (OSError, RuntimeError, ValueError, TypeError, yaml.YAMLError):
        return None


def local_ai_authorized(config: dict) -> bool:
    return _authorized_launch(config) is not None


def _invoke(prompt: str, config: dict, launch: _Launch, timeout: float) -> str:
    from bosshunter.ai.credentials import AIRequestError

    service, command, model = launch.service, launch.command, launch.model
    with tempfile.TemporaryDirectory(prefix="bosshunter-ai-") as workspace:
        output = Path(workspace) / "answer.txt"
        if service == "codex_cli":
            args = [*command, "exec", "--ignore-user-config", "--ignore-rules",
                    "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
                    "-c", 'approval_policy="never"', "-c", "features.shell_tool=false",
                    "-c", "features.apps=false", "-c", "features.remote_plugin=false",
                    "-c", 'web_search="disabled"',
                    "--output-last-message", str(output)]
        else:
            args = [*command, "--print", "--output-format", "json", "--tools", "",
                    "--disallowedTools", "mcp__*", "--strict-mcp-config",
                    "--mcp-config", '{"mcpServers":{}}', "--setting-sources", "",
                    "--settings", '{"disableAllHooks":true}',
                    "--disable-slash-commands", "--no-session-persistence"]
        if model:
            args.extend(["--model", model])
        if service == "codex_cli":
            args.append("-")
        if stop_requested(config):
            raise OperationCancelled("用户已请求停止")
        try:
            process = subprocess.Popen(
                args, cwd=workspace, env=launch.env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", shell=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                start_new_session=os.name != "nt",
            )
        except OSError:
            raise AIRequestError("local_tool", "无法启动本机 AI 工具，请检查安装") from None
        deadline = time.monotonic() + timeout
        # A single communicate() call owns stdin/stdout/stderr concurrently.
        # Retrying communicate(input=None) after a short timeout abandons the
        # unwritten remainder of a prompt larger than the pipe buffer when
        # the child is slow to start reading, so it can never finish and is
        # misreported as a network timeout. Run it in a worker thread and
        # poll stop/deadline here instead.
        outcome: dict = {}

        def communicate() -> None:
            try:
                outcome["stdout"], outcome["stderr"] = process.communicate(input=prompt)
            except BaseException as exc:  # surfaced on the calling thread below
                outcome["error"] = exc

        worker = threading.Thread(
            target=communicate, name="bosshunter-local-ai-io", daemon=True
        )
        worker.start()
        try:
            while worker.is_alive():
                if stop_requested(config):
                    raise OperationCancelled("用户已请求停止")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AIRequestError("network", "本机 AI 调用超时，请检查工具登录状态和网络")
                worker.join(min(0.2, remaining))
        finally:
            if process.poll() is None:
                # The worker owns communicate(); killing must not start a
                # second concurrent communicate() on the same pipes.
                _kill_process_tree(process, reap=False)
            worker.join(timeout=5)
            if worker.is_alive():
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream:
                        stream.close()
                worker.join(timeout=1)
        if "error" in outcome:
            raise AIRequestError("local_tool", "无法启动本机 AI 工具，请检查安装") from None
        stdout, stderr = outcome.get("stdout", ""), outcome.get("stderr", "")
        if process.returncode:
            raise _process_error(stdout, stderr)
        if service == "codex_cli":
            text = output.read_text(encoding="utf-8").strip() if output.is_file() else ""
        else:
            try:
                payload = json.loads(stdout)
            except ValueError:
                payload = {}
            if isinstance(payload, dict) and payload.get("is_error"):
                raise _process_error(stdout, stderr)
            text = payload.get("result", "") if isinstance(payload, dict) else ""
        if not isinstance(text, str) or not text.strip():
            raise AIRequestError("empty_response", "本机 AI 没有返回有效文本")
        return text.strip()


def _kill_process_tree(process: subprocess.Popen, *, reap: bool = True) -> None:
    """Include the native Codex child spawned by its npm Node launcher."""
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=5, creationflags=subprocess.CREATE_NO_WINDOW, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()
    if not reap:
        return
    try:
        process.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        # Do not let a detached grandchild holding a pipe block task shutdown.
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream:
                stream.close()


def verify_local_ai(config: dict) -> str:
    """Issue a tiny real request; return a grant only after a correct response."""
    from bosshunter.ai.credentials import AIRequestError

    launch = _prepare_launch(config)
    identity = launch.identity()
    reply = _invoke(f"Reply with exactly {PROBE_REPLY}. Do not use tools.", config, launch, 60)
    if reply != PROBE_REPLY or identity != _prepare_launch(config).identity():
        raise AIRequestError("local_verification", "本机 AI 验证未通过，请检查工具和模型后重试")
    return identity


def call_local_text(prompt: str, config: dict, timeout: float | None = None) -> str:
    from bosshunter.ai.credentials import AIRequestError, _coerce_timeout

    launch = _authorized_launch(config)
    if launch is None:
        raise AIRequestError("local_authorization", "本机 AI 尚未验证授权，或工具/模型已变更，请到 AI 设置重新授权")
    return _invoke(prompt, config, launch, _coerce_timeout(timeout or config["ai"].get("timeout_seconds")))
