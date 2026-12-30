"""User-facing Browser Runtime diagnostics."""

from __future__ import annotations

import json
import time
from typing import Any

from urllib.parse import urlsplit

import httpx
from rich.console import Console
from rich.markup import escape

from bosshunter.browser import evaluate
from bosshunter.browser.client import RuntimeClient
from bosshunter.browser.runtime import check_node_available, ensure_runtime, get_runtime_url, runtime_health, runtime_targets

_PRODUCT_NAME_PREFIXES: tuple[tuple[str, str], ...] = (
    ("Edg/", "Microsoft Edge"),
    ("OPR/", "Opera"),
    ("Opera/", "Opera"),
    ("Vivaldi/", "Vivaldi"),
    ("Brave/", "Brave Browser"),
    ("Chromium/", "Chromium"),
    ("HeadlessChrome/", "Chromium"),
    ("Chrome/", "Google Chrome"),
)

_NON_CHROMIUM_MARKERS = (
    "firefox",
    "safari",
    "webkit",
    "gecko",
    "tor browser",
    "orion",
    "zen",
)

_SUPPORTED_CHROMIUM_NAMES = {
    "Google Chrome",
    "Google Chrome Canary",
    "Google Chrome Beta",
    "Google Chrome Dev",
    "Microsoft Edge",
    "Microsoft Edge Beta",
    "Microsoft Edge Dev",
    "Chromium",
    "Chromium 浏览器",
    "ego lite",
    "ego",
    "Brave",
    "Brave Browser",
    "Arc",
    "Vivaldi",
    "Opera",
    "Opera GX",
    "Dia",
    "Comet",
    "Thorium",
    "Helium",
}


def identify_browser_from_product(
    product: str | None,
    fallback_name: str | None = None,
) -> tuple[str | None, str | None]:
    """Map a CDP Browser product string to a canonical ``(product, display_name)``."""
    raw_product = str(product or "").strip() or None
    raw_name = str(fallback_name or "").strip() or None
    mapped_name = None
    if raw_product:
        for prefix, label in _PRODUCT_NAME_PREFIXES:
            if raw_product.startswith(prefix):
                mapped_name = label
                break
    if mapped_name and mapped_name != "Google Chrome":
        return raw_product, mapped_name
    if raw_name:
        return raw_product, raw_name
    return raw_product, mapped_name


def is_supported_chromium_browser(browser_name: str, product: str) -> bool:
    """Return True for any Chromium-based browser exposing standard CDP."""
    name = str(browser_name or "").strip()
    prod = str(product or "").strip()
    if not name and not prod:
        return True
    combined_lower = f"{name} {prod}".lower()
    if any(marker in combined_lower for marker in _NON_CHROMIUM_MARKERS):
        return False
    if name in _SUPPORTED_CHROMIUM_NAMES:
        return True
    if any(prod.startswith(prefix) for prefix, _ in _PRODUCT_NAME_PREFIXES):
        return True
    return False


ZHILIAN_PAGE_STATE_SCRIPT = """
(() => {
  const text = document.body ? document.body.innerText : '';
  const searchInput = document.querySelector('input[placeholder="输入职位、公司等搜索"], input[placeholder*="职位、公司"]');
  if (/验证码|滑块|访问频繁|频率限制|账号异常|拒绝访问/.test(text)) {
    return JSON.stringify({status: 'blocked', message: '智联页面受到验证码、频率限制或账号异常拦截'});
  }
  const strongLoginWallText = /登录查看更多|登录查看全部|立即登录/.test(text);
  const loginWallText = /请先登录|请登录|登录后(?:查看|继续|获取)|登录失效|账号登录|扫码登录/.test(text);
  const loginDialog = Boolean(document.querySelector('[role="dialog"], .login-dialog, [class*="login-modal"], [class*="login-dialog"]'));
  if (strongLoginWallText || (loginWallText && (!searchInput || loginDialog))) {
    return JSON.stringify({status: 'login_required', message: '智联页面要求登录'});
  }
  if (searchInput) {
    return JSON.stringify({status: 'ready', message: '已发现智联搜索框，未发现登录墙'});
  }
  return JSON.stringify({status: 'selector_changed', message: '未识别到智联搜索页结构'});
})()
"""

BOSS_PAGE_STATE_SCRIPT = """
(() => {
  const url = String(location.href || '');
  const text = (document.body ? document.body.innerText : '').slice(0, 6000);
  const captcha = document.querySelector(
    '.geetest_panel, .captcha, [class*="captcha"], [id*="captcha"], iframe[src*="captcha"], iframe[src*="verify"]'
  );
  if (captcha || /captcha|security-check|\\/verify/i.test(url)) {
    return JSON.stringify({status: 'blocked', message: 'BOSS 直聘页面需要安全验证'});
  }
  const loginForm = document.querySelector(
    '.login-entry-page, .scan-login, .sign-wrap-v2, .login-dialog-wrapper, .boss-login-dialog, .sms-form-wrapper'
  );
  if (/\\/web\\/user\\/(?:login|\\?ka=header-login)|\\/login\\b|signin/i.test(url) || loginForm) {
    return JSON.stringify({status: 'login_required', message: 'BOSS 直聘尚未登录'});
  }
  const loginBtn = document.querySelector(
    '.header-login-btn, a[href*="/web/user/?ka=header-login"], a[href*="/web/user/login"]'
  );
  if (loginBtn) {
    return JSON.stringify({status: 'login_required', message: 'BOSS 直聘尚未登录'});
  }
  const loggedInMarker = document.querySelector(
    '.nav-figure, .user-nav, [ka="header-username"], .header-nav-user, a[href*="/web/geek/chat"], a[href*="/web/geek/resume"]'
  );
  if (loggedInMarker) {
    return JSON.stringify({status: 'logged_in', message: 'BOSS 直聘已登录'});
  }
  if (/登录\\/注册|扫码登录|APP扫码登录|短信登录/.test(text)) {
    return JSON.stringify({status: 'login_required', message: 'BOSS 直聘尚未登录'});
  }
  return JSON.stringify({status: 'unknown', message: '无法确认 BOSS 直聘登录状态'});
})()
"""

PLATFORM_TAB_URLS: dict[str, dict[str, str]] = {
    "boss": {
        "host": "zhipin.com",
        "home_url": "https://www.zhipin.com",
        "login_url": "https://www.zhipin.com/web/user/?ka=header-login",
    },
    "zhilian": {
        "host": "zhaopin.com",
        "home_url": "https://www.zhaopin.com",
        "login_url": "https://www.zhaopin.com",
    },
    "51job": {
        "host": "51job.com",
        "home_url": "https://we.51job.com",
        "login_url": "https://we.51job.com",
    },
    "liepin": {
        "host": "liepin.com",
        "home_url": "https://www.liepin.com",
        "login_url": "https://www.liepin.com",
    },
    "yupao": {
        "host": "yupao.com",
        "home_url": "https://www.yupao.com",
        "login_url": "https://www.yupao.com",
    },
    "workbench": {
        "host": "127.0.0.1:8686",
        "home_url": "http://127.0.0.1:8686/",
        "login_url": "http://127.0.0.1:8686/",
    },
}


def _find_tab(targets: list[dict[str, Any]], host: str) -> dict[str, Any] | None:
    return next((t for t in targets if isinstance(t, dict) and host in str(t.get("url", ""))), None)


def _evaluate_page_state(
    target: dict[str, Any] | None,
    script: str,
    *,
    missing_message: str,
    missing_id_message: str,
    error_message: str,
    invalid_message: str,
    config: dict[str, Any] | None = None,
    client: RuntimeClient | None = None,
) -> dict[str, str]:
    if not isinstance(target, dict):
        return {"status": "missing", "message": missing_message}
    target_id = str(target.get("targetId") or target.get("id") or "").strip()
    if not target_id:
        return {"status": "unknown", "message": missing_id_message}
    try:
        if client is not None:
            raw = client.evaluate(target_id, script, timeout=5)
        elif config is not None:
            raw = RuntimeClient(config).evaluate(target_id, script, timeout=5)
        else:
            raw = evaluate(target_id, script, timeout=5)
    except Exception:
        return {"status": "unknown", "message": error_message}

    if isinstance(raw, dict):
        return {str(key): str(value) for key, value in raw.items()}
    if isinstance(raw, str):
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            payload = None
        if isinstance(payload, dict):
            return {str(key): str(value) for key, value in payload.items()}
    return {"status": "unknown", "message": invalid_message}


def inspect_zhilian_page(
    target: dict[str, Any] | None,
    config: dict[str, Any] | None = None,
    *,
    client: RuntimeClient | None = None,
) -> dict[str, str]:
    """Inspect only the visible DOM state of an existing Zhilian tab."""
    return _evaluate_page_state(
        target,
        ZHILIAN_PAGE_STATE_SCRIPT,
        missing_message="未发现智联招聘页面",
        missing_id_message="智联页面缺少可检查的标签页标识",
        error_message="智联页面状态检查失败，请重新检查浏览器连接",
        invalid_message="智联页面状态检查未返回有效结果",
        config=config,
        client=client,
    )


def inspect_boss_page(
    target: dict[str, Any] | None,
    config: dict[str, Any] | None = None,
    *,
    client: RuntimeClient | None = None,
) -> dict[str, str]:
    """Inspect only the visible DOM state of an existing BOSS tab."""
    return _evaluate_page_state(
        target,
        BOSS_PAGE_STATE_SCRIPT,
        missing_message="未发现 BOSS 直聘页面",
        missing_id_message="BOSS 页面缺少可检查的标签页标识",
        error_message="BOSS 页面状态检查失败，请重新检查浏览器连接",
        invalid_message="BOSS 页面状态检查未返回有效结果",
        config=config,
        client=client,
    )


def ensure_platform_tab(
    platform: str = "boss",
    config: dict[str, Any] | None = None,
    *,
    only_if_unlogged: bool = False,
    workbench_url: str | None = None,
) -> dict[str, Any]:
    """Open or activate a platform tab in the connected Chromium debug browser.

    When ``only_if_unlogged=True`` for ``boss``:
    - If a logged-in BOSS tab already exists, leaves tabs untouched.
    - If a BOSS tab exists but is not logged in, activates it and navigates to login.
    - If no BOSS tab exists (e.g. closed by user), opens BOSS in the foreground and
      redirects to login if the browser session is not yet logged in.
    """
    base_spec = PLATFORM_TAB_URLS.get(platform)
    if not base_spec:
        raise ValueError(f"不支持的平台：{platform}")
    spec = dict(base_spec)
    if platform == "workbench" and workbench_url:
        parsed_wb = urlsplit(workbench_url.strip())
        if parsed_wb.netloc:
            normalized_wb = f"{parsed_wb.scheme or 'http'}://{parsed_wb.netloc}/"
            spec["host"] = parsed_wb.netloc
            spec["home_url"] = normalized_wb
            spec["login_url"] = normalized_wb

    try:
        ensure_runtime(config)
    except OSError:
        return {"ok": False, "action": "disconnected", "message": "浏览器运行组件启动失败"}

    targets = runtime_targets(config)
    if not isinstance(targets, list):
        return {"ok": False, "action": "disconnected", "message": "未连接到浏览器远程调试"}

    client = RuntimeClient(config)
    existing = _find_tab(targets, spec["host"])
    if existing:
        target_id = str(existing.get("targetId") or existing.get("id") or "").strip()
        if platform == "boss":
            page_state = inspect_boss_page(existing, config=config, client=client)
            status = page_state.get("status", "unknown")
            if status == "logged_in":
                if only_if_unlogged:
                    return {"ok": True, "action": "already_logged_in", "target_id": target_id, "logged_in": True}
                if target_id:
                    client.activate_tab(target_id)
                return {"ok": True, "action": "activated", "target_id": target_id, "logged_in": True}
            if status == "login_required":
                if target_id:
                    url = str(existing.get("url") or "")
                    if "/web/user/" not in url and "/login" not in url.lower():
                        client.navigate(target_id, spec["login_url"])
                    client.activate_tab(target_id)
                return {"ok": True, "action": "opened_login", "target_id": target_id, "logged_in": False}
            if status == "blocked":
                if target_id:
                    client.activate_tab(target_id)
                return {"ok": True, "action": "activated_blocked", "target_id": target_id, "logged_in": False}
            if not only_if_unlogged and target_id:
                client.activate_tab(target_id)
                return {"ok": True, "action": "activated", "target_id": target_id, "logged_in": None}
            return {"ok": True, "action": "kept_existing", "target_id": target_id, "logged_in": None}

        if target_id:
            client.activate_tab(target_id)
        return {"ok": True, "action": "activated", "target_id": target_id}

    target_id = client.new_tab(spec["home_url"], background=False)
    if not target_id:
        return {"ok": False, "action": "open_failed", "message": f"无法在浏览器中打开 {platform} 页面"}

    if platform == "boss":
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            info = client.info(target_id)
            if info and info.get("ready") == "complete":
                break
            time.sleep(0.3)
        page_state = inspect_boss_page({"targetId": target_id, "url": spec["home_url"]}, config=config, client=client)
        status = page_state.get("status", "unknown")
        if status == "login_required":
            client.navigate(target_id, spec["login_url"])
            client.activate_tab(target_id)
            return {"ok": True, "action": "opened_login", "target_id": target_id, "logged_in": False}
        client.activate_tab(target_id)
        return {"ok": True, "action": "opened_new", "target_id": target_id, "logged_in": status == "logged_in"}

    client.activate_tab(target_id)
    return {"ok": True, "action": "opened_new", "target_id": target_id}


def run_browser_diagnostics(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Collect Browser Runtime readiness state."""
    node = check_node_available()
    startup_failed = False
    try:
        ensure_runtime(config)
    except OSError:
        startup_failed = True
    runtime_url = get_runtime_url(config)
    health = runtime_health(config)
    runtime_ready = bool(health and health.get("runtime") == "bosshunter")
    targets = runtime_targets(config) if runtime_ready else None
    if runtime_ready:
        # `/targets` establishes the CDP connection. Refresh health afterwards
        # so browser product/version information is available to diagnostics.
        health = runtime_health(config) or health
    chrome_ready = isinstance(targets, list)
    boss_tab = _find_tab(targets, "zhipin.com") if chrome_ready else None
    zhilian_tab = _find_tab(targets, "zhaopin.com") if chrome_ready else None
    client = RuntimeClient(config) if config is not None and (boss_tab or zhilian_tab) else None
    boss_page = inspect_boss_page(boss_tab, config=config, client=client) if boss_tab else None
    zhilian_page = inspect_zhilian_page(zhilian_tab, config=config, client=client) if zhilian_tab else None
    browser_product, browser_name = _browser_identity(health)

    errors: list[str] = []
    if not node.get("available") and not runtime_ready:
        errors.append("Node.js is required for BossHunter Browser Runtime.")
    if not runtime_ready:
        if health and health.get("runtime") != "bosshunter":
            errors.append("Runtime port is occupied by a non-BossHunter service.")
        elif startup_failed:
            errors.append("BossHunter Browser Runtime process could not be started.")
        else:
            errors.append("BossHunter Browser Runtime is not ready.")
    if runtime_ready and targets is None:
        errors.append("Chrome is not connected to Browser Runtime.")

    return {
        "node": node,
        "runtime": runtime_ready,
        "chrome": chrome_ready,
        "targets": targets or [],
        "boss_tab": boss_tab,
        "boss_page": boss_page,
        "zhilian_tab": zhilian_tab,
        "zhilian_page": zhilian_page,
        "errors": errors,
        "runtime_url": runtime_url,
        "health": health,
        "browser_product": browser_product,
        "browser_name": browser_name,
    }


def _browser_identity(health: dict[str, Any] | None) -> tuple[str | None, str | None]:
    """Return browser identity, including fallback support for older runtimes."""
    health = health or {}
    product = health.get("browserProduct")
    name = health.get("browserName")
    if product or name:
        return identify_browser_from_product(product, name)

    port = health.get("chromePort")
    if not port:
        return None, None
    try:
        result = httpx.get(f"http://127.0.0.1:{int(port)}/json/version", timeout=2, trust_env=False)
        result.raise_for_status()
        product = result.json().get("Browser")
    except (httpx.HTTPError, TypeError, ValueError):
        return None, None

    return identify_browser_from_product(product if isinstance(product, str) else None)


def print_browser_diagnostics(config: dict[str, Any] | None = None, console: Console | None = None) -> bool:
    """Print actionable runtime diagnostics. Returns True when runtime and Chrome are ready."""
    out = console or Console()
    out.print("[bold]正在检测 Browser Runtime...[/bold]")
    result = run_browser_diagnostics(config)

    node = result["node"]
    if node.get("available"):
        out.print(f"[green]✓[/green] Node.js 可用: {escape(str(node.get('version') or 'unknown'))}")
    else:
        out.print("[red]✗[/red] Node.js 不可用")
        out.print("  BossHunter 内置浏览器运行时需要 Node.js。请安装 Node.js 22+ 后重试。")

    runtime_url = escape(str(result["runtime_url"]))
    if result["runtime"]:
        out.print(f"[green]✓[/green] BossHunter CDP Runtime 已启动: {runtime_url}")
    else:
        out.print(f"[red]✗[/red] BossHunter CDP Runtime 未就绪: {runtime_url}")
        if any("non-BossHunter" in error for error in result["errors"]):
            out.print("  端口已被非 BossHunter 服务占用，请停止旧的 CDP Proxy 或在 config.yaml 中修改 browser.proxy_port。")
        elif any("could not be started" in error for error in result["errors"]):
            out.print("  浏览器运行组件进程启动失败，请检查 Node.js 可执行文件及运行权限后重试。")

    if result["chrome"]:
        browser_label = escape(str(result.get("browser_name") or "Chromium 浏览器"))
        out.print(f"[green]✓[/green] 已连接浏览器: {browser_label}")
    elif any("non-BossHunter" in error for error in result["errors"]):
        out.print("[yellow]![/yellow] 暂未检测 Chrome/Chromium：Browser Runtime 端口被占用，无法启动内置 Runtime。")
    elif not result["runtime"]:
        out.print("[yellow]![/yellow] 暂未检测 Chrome/Chromium：请先解决 Browser Runtime 连接问题。")
    else:
        out.print("[red]✗[/red] Browser Runtime 已启动，但未能连接 Chrome/Chromium 远程调试。")
        out.print("  请打开任意 Chromium 内核浏览器（Chrome / Microsoft Edge / Brave 等），访问 chrome://inspect/#remote-debugging（Edge 为 edge://inspect）勾选远程调试。")
        out.print("  或通过启动器以 --remote-debugging-port=9222 启动独立调试窗口。")

    if result["boss_tab"]:
        title = escape(str(result["boss_tab"].get("title", "")))
        boss_state = (result.get("boss_page") or {}).get("status")
        if boss_state == "login_required":
            out.print(f"[yellow]![/yellow] 已发现 BOSS直聘 页面但尚未登录: {title}")
        else:
            out.print(f"[green]✓[/green] 发现 BOSS直聘 页面: {title}")
    else:
        out.print("[yellow]![/yellow] 未发现 BOSS直聘 页面，请在浏览器中打开 www.zhipin.com 并登录")

    return bool(result["runtime"] and result["chrome"])
