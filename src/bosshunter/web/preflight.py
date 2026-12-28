"""Structured, user-facing checks before starting a workbench task."""

from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from typing import Any

import httpx

from bosshunter import __version__
from bosshunter.ai.credentials import (
	ai_uses_no_auth,
	get_ai_api_key,
	get_ai_base_url,
	get_ai_base_url_source,
	get_ai_extra_headers,
	get_ai_key_source,
	get_ai_provider,
	get_ai_service,
)
from bosshunter.browser.diagnostics import run_browser_diagnostics
from bosshunter.collection.orchestrator import normalize_collection_options

VALID_MODES = {"full", "collect", "rescore", "monitor"}


def _header_credential(value: object) -> str | None:
	"""Return a header-safe credential, or None if it contains illegal characters.

	首尾空白（env 凭证常见的尾随换行）直接 strip；内部空白、控制字符或
	非 ASCII 字符（如误填中文占位符）会让 httpx 请求头规范化抛
	UnicodeEncodeError 或误报连接失败，须在发请求前拦下。空值返回 ""。
	"""
	if value is None:
		return ""
	if not isinstance(value, str):
		return None
	cleaned = value.strip()
	if any(ord(char) <= 32 or ord(char) >= 127 for char in cleaned):
		return None
	return cleaned


def _invalid_credential_check(severity: str) -> dict[str, str]:
	return _check(
		"ai_credentials",
		"AI API Key",
		severity,
		"API Key 包含非法字符",
		"当前 API Key/Auth Token 含有空格、换行或非 ASCII 字符（如误填中文占位符），请重新粘贴完整凭证后保存。",
		"config",
	)


def collect_preflight_checks(mode: str, config: dict, options: dict | None = None) -> list[dict[str, str]]:
	"""Collect configuration, AI connectivity, and browser readiness checks."""
	collection_options = None
	if mode == "collect":
		try:
			collection_options = normalize_collection_options(config, options)
		except ValueError as exc:
			return [_check("collection_options", "采集参数", "error", str(exc), "请在岗位采集窗口修正平台、关键词、城市或目标数量。", "config")]
		checks = _configuration_checks(mode, config, collection_options)
		checks.extend(_collection_city_checks(collection_options))
	else:
		checks = _configuration_checks(mode, config, options)
	if mode not in VALID_MODES:
		return checks
	ai_required = mode in {"full", "rescore"} or (
		mode == "collect" and bool(collection_options and collection_options.get("auto_score"))
	)
	browser_required = mode != "rescore"

	if mode == "collect" and not ai_required:
		# Pure collection must not perform an AI connectivity request. This keeps
		# ``auto_score=false`` genuinely AI-free even when credentials are saved.
		checks.append(_check("ai_connection", "AI 接口连接", "pass", "纯采集不需要 AI", "关闭“采集后自动评分”时不会调用 AI。"))
		try:
			checks.extend(check_browser_connection(deepcopy(config), collection_options))
		except Exception:
			checks.append(_check("browser_runtime", "浏览器连接", "error", "浏览器连接检测失败", "请重新启动 BossHunter 后再试。", "browser"))
		return checks

	if not browser_required:
		try:
			checks.extend(check_ai_connection(deepcopy(config), True))
		except Exception:
			checks.append(_check("ai_connection", "AI 接口连接", "error", "AI 接口检测失败", "请检查 AI 设置后重试。", "config"))
		return checks

	with ThreadPoolExecutor(max_workers=2) as executor:
		ai_future = executor.submit(check_ai_connection, deepcopy(config), ai_required)
		browser_future = executor.submit(check_browser_connection, deepcopy(config), collection_options)
		for future, fallback in (
			(ai_future, _check("ai_connection", "AI 接口连接", "error", "AI 接口检测失败", "请检查 AI 设置后重试。", "config")),
			(
				browser_future,
				_check(
					"browser_runtime",
					"浏览器连接",
					"error",
					"浏览器连接检测失败",
					"请重新启动 BossHunter 后再试。",
					"browser",
				),
			),
		):
			try:
				checks.extend(future.result())
			except Exception:
				checks.append(fallback)
	if mode == "full":
		try:
			full_options = normalize_collection_options(config, options)
		except ValueError as exc:
			checks.append(
				_check(
					"full_flow_platform",
					"全流程采集设置",
					"error",
					str(exc),
					"请在全流程采集设置中选择平台并填写关键词、城市和目标数量。",
					"config",
				)
			)
		else:
			checks.extend(_collection_city_checks(full_options))
			checks.append(
				_check(
					"full_flow_platform",
					"全流程平台能力",
					"pass",
					"已选择的平台均接入全流程",
					f"执行顺序：{' → '.join(full_options.get('platform_order', []))}；只有支持投递的平台可进入全流程。",
				)
			)
	return checks


def _collection_city_checks(options: dict) -> list[dict[str, str]]:
	boss = options.get("platforms", {}).get("boss", {})
	unresolved = [city for city in boss.get("cities", []) if not boss.get("city_codes", {}).get(city)]
	if not unresolved:
		return []
	return [_check(
		"boss_cities", "BOSS 搜索地区", "warning", f"将跳过未识别地区：{'、'.join(unresolved)}",
		"其他有效城市继续采集；原配置保留。省份不会自动替换成省会；如需该地区，请填写具体城市或提供已确认的 BOSS 地区编码。", "config",
	)]


def check_ai_connection(config: dict, required: bool = True) -> list[dict[str, str]]:
	"""Validate AI credentials and perform a no-token model-list request."""
	return [*_check_ai_connection(config, required), *_python_runtime_checks()]


def _check_ai_connection(config: dict, required: bool) -> list[dict[str, str]]:
	"""Run the AI configuration and connectivity checks."""
	from bosshunter.ai.local_cli import is_local_ai, local_ai_authorized
	if is_local_ai(config):
		authorized = local_ai_authorized(config)
		return [_check(
			"ai_connection", "本机 AI 授权", "pass" if authorized else ("error" if required else "warning"),
			"本机 AI 已验证授权" if authorized else "本机 AI 尚未授权或工具/模型已变更",
			"执行任务时由工具使用自身登录状态；请确保登录和额度仍然有效。" if authorized
			else "打开“配置 → AI 设置”，保存工具和模型选择后点击“验证并授权”。",
			"config",
		)]
	ai_cfg = config.get("ai", {}) if isinstance(config.get("ai"), dict) else {}
	severity = "error" if required else "warning"
	provider = get_ai_provider(config)
	service = get_ai_service(config)
	credential = _header_credential(get_ai_api_key(config))
	if credential is None:
		return [_invalid_credential_check(severity)]
	key_source = get_ai_key_source(config)
	base_url_value = get_ai_base_url(config)
	base_url_source = get_ai_base_url_source(config)
	model = str(ai_cfg.get("model") or "").strip()
	if not credential and not ai_uses_no_auth(config):
		return [
			_check(
				"ai_credentials",
				"AI API Key",
				severity,
				"尚未填写 AI API Key",
				"打开“配置 → AI 设置”，填写 API Key 并保存。单独监测仍可启动，但无法生成 AI 回复或定制简历。",
				"config",
			)
		]
	if not model:
		return [
			_check(
				"ai_model",
				"AI 模型",
				severity,
				"尚未填写模型名称",
				"打开“配置 → AI 设置”，填写接口支持的模型名称。",
				"config",
			)
		]

	base_url = str(base_url_value or "").strip()
	if service == "custom" and not base_url:
		return [
			_check(
				"ai_base_url",
				"AI Base URL",
				severity,
				"兼容 API 缺少 Base URL",
				"打开“配置 → AI 设置”，填写服务商提供的 Base URL。",
				"config",
			)
		]

	# Gateways that require non-secret routing headers (e.g. x-opencode-session)
	# reject /models without them, while actual AI calls already send them.
	# Auth headers are written last so config can never shadow real credentials.
	if provider == "openai_compatible":
		models_url = f"{base_url.rstrip('/')}/models"
		headers = dict(get_ai_extra_headers(config))
		if credential:
			headers["Authorization"] = f"Bearer {credential}"
	else:
		root = base_url.rstrip('/') if base_url else "https://api.anthropic.com"
		models_url = f"{root}/models" if root.endswith('/v1') else f"{root}/v1/models"
		# 凭证块整体优先：config 任一凭证字段非空就不读 env，与 credentials 解析保持一致。
		config_token = ai_cfg.get("auth_token")
		config_key = ai_cfg.get("api_key")
		if isinstance(config_token, str) and config_token:
			auth_token = config_token
		elif isinstance(config_key, str) and config_key:
			auth_token = None
		else:
			auth_token = os.environ.get("ANTHROPIC_AUTH_TOKEN")
		headers = dict(get_ai_extra_headers(config))
		if ai_cfg.get("api_key") or ai_cfg.get("auth_token"):
			raw_auth_token = ai_cfg.get("auth_token")
		else:
			raw_auth_token = os.environ.get("ANTHROPIC_AUTH_TOKEN")
		auth_token = _header_credential(raw_auth_token)
		if auth_token is None:
			return [_invalid_credential_check(severity)]
		headers["anthropic-version"] = "2023-06-01"
		if auth_token:
			headers["Authorization"] = f"Bearer {auth_token}"
		else:
			headers["x-api-key"] = str(credential)

	try:
		result = httpx.get(models_url, headers=headers, timeout=8, follow_redirects=False, trust_env=False)
	except httpx.TimeoutException:
		return [
			_check(
				"ai_connection",
				"AI 接口连接",
				severity,
				"AI 接口连接超时",
				"请检查 Base URL、网络或代理设置，然后重新检测。",
				"config",
			)
		]
	except httpx.InvalidURL:
		return [
			_check(
				"ai_connection",
				"AI 接口连接",
				severity,
				"AI 接口地址无效",
				"请检查 Base URL 是否填写正确；IPv6 地址需用方括号包裹，如 http://[::1]:8000。",
				"config",
			)
		]
	except httpx.HTTPError:
		return [
			_check(
				"ai_connection",
				"AI 接口连接",
				severity,
				"无法连接 AI 接口",
				"请检查 Base URL、网络或代理设置，然后重新检测。",
				"config",
			)
		]
	except TypeError:
		# Dependency initialization errors may echo request data, so never expose
		# the original exception text in this user-facing diagnostic.
		return [
			_check(
				"ai_runtime",
				"AI 运行环境",
				severity,
				"AI 请求尚未发出：本地 Python/HTTPX 运行环境异常",
				f"当前 Python {sys.version.split()[0]}、HTTPX {httpx.__version__}、BossHunter {__version__}；"
				"请使用稳定版 Python 3.11、3.12 或 3.13，并重新创建虚拟环境。",
			)
		]

	if result.status_code in {401, 403}:
		return [
			_check(
				"ai_connection",
				"AI 接口连接",
				severity,
				"API Key 验证失败",
				"服务商拒绝了当前凭证，请核对 API Key 是否正确、有效且有权限。",
				"config",
			)
		]
	if result.status_code in {404, 405}:
		return [
			_check(
				"ai_connection",
				"AI 接口连接",
				"warning",
				"接口可访问，但无法自动验证模型",
				"该兼容服务未提供模型列表接口；BossHunter 启动时仍会尝试消息接口。",
				"config",
			)
		]
	if result.status_code == 429:
		return [
			_check(
				"ai_connection",
				"AI 接口连接",
				"warning",
				"AI 接口已连接，但当前被限流",
				"请检查额度或稍后重试。",
				"config",
			)
		]
	if 300 <= result.status_code < 400:
		return [
			_check(
				"ai_connection",
				"AI 接口连接",
				severity,
				f"AI 接口返回重定向状态 {result.status_code}",
				"为避免跨源泄露认证头，预检不自动跟随重定向；请填写服务商提供的最终 Base URL。",
				"config",
			)
		]
	if result.status_code >= 400:
		return [
			_check(
				"ai_connection",
				"AI 接口连接",
				severity,
				f"AI 接口返回异常状态 {result.status_code}",
				"请检查 Base URL、API Key 和服务商状态。",
				"config",
			)
		]

	return [
		_check(
			"ai_connection",
			"AI 接口连接",
			"pass",
			"AI 接口连接正常",
			(f"已连接无需认证的模型服务，当前模型：{model}。" if ai_uses_no_auth(config) else
			f"已验证凭证和服务地址，当前模型：{model}；Key 来源：{key_source or '未知'}；Base URL 来源：{base_url_source or '官方默认'}。")
			+ "本次仅检测模型列表接口，未发送生成请求；评分等任务的参数兼容性需在实际调用时验证。",
		)
	]


def _python_runtime_checks() -> list[dict[str, str]]:
	"""Warn when dependency behavior may differ on a prerelease interpreter."""
	if sys.version_info.releaselevel == "final":
		return []
	return [
		_check(
			"python_runtime",
			"Python 运行环境",
			"warning",
			"当前使用的是 Python 预发布版本",
			f"检测到 Python {sys.version.split()[0]}；预发布解释器可能与 HTTP 客户端不兼容。"
			"请使用稳定版 Python 3.11、3.12 或 3.13，并重新创建虚拟环境。",
		)
	]


def check_browser_connection(config: dict, collection_options: dict | None = None) -> list[dict[str, str]]:
	"""Translate Browser Runtime diagnostics into actionable checks."""
	result = run_browser_diagnostics(config)
	checks: list[dict[str, str]] = []
	node = result.get("node") or {}
	errors = [str(error) for error in result.get("errors") or []]

	if result.get("runtime"):
		checks.append(
			_check(
				"browser_runtime",
				"浏览器运行组件",
				"pass",
				"BossHunter 浏览器运行组件正常",
				f"本地连接地址：{result.get('runtime_url') or '已就绪'}。",
			)
		)
	elif not node.get("available"):
		checks.append(
			_check(
				"browser_runtime",
				"浏览器运行组件",
				"error",
				"缺少可用的 Node.js",
				"BossHunter 无法启动浏览器连接组件，请安装 Node.js 22+ 后重启。",
				"browser",
			)
		)
	else:
		if any("non-BossHunter" in error for error in errors):
			message = "浏览器连接端口被其他程序占用"
			detail = "请停止占用本地 Runtime 端口的程序，或修改 browser.proxy_port 后重启。"
		elif any("could not be started" in error for error in errors):
			message = "BossHunter 浏览器运行组件进程启动失败"
			detail = "请检查 Node.js 可执行文件及运行权限；运行 bosshunter connect 重新诊断。"
		else:
			message = "无法连接 BossHunter 浏览器运行组件"
			detail = f"本地连接地址：{result.get('runtime_url') or '未知'}。请重新启动 BossHunter；若仍失败，运行 bosshunter connect 查看终端诊断。"
		checks.append(_check("browser_runtime", "浏览器运行组件", "error", message, detail, "browser"))

	if result.get("runtime") and not result.get("chrome"):
		checks.append(
			_check(
				"chrome_connection",
				"Chrome 远程调试",
				"error",
				"没有连接到开启远程调试的 Google Chrome",
				"请打开 Google Chrome，访问 chrome://inspect/#remote-debugging，并开启 Allow remote debugging，然后重新检测。",
				"browser",
			)
		)
	elif result.get("chrome"):
		product = str(result.get("browser_product") or "").strip()
		browser_name = str(result.get("browser_name") or "").strip()
		is_google_chrome = (
			browser_name in {"Google Chrome", "Google Chrome Canary"}
			if browser_name
			else not product or product.startswith("Chrome/")
		)
		if not is_google_chrome:
			detected_browser = browser_name or product
			checks.append(
				_check(
					"chrome_product",
					"浏览器类型",
					"error",
					f"当前连接的不是 Google Chrome（{detected_browser}）",
					"请关闭当前调试连接，改用 Google Chrome 开启远程调试后重新检测。",
					"browser",
				)
			)
		else:
			browser_text = browser_name or product
			product_text = f"（{browser_text}）" if browser_text else ""
			checks.append(
				_check(
					"chrome_connection",
					"Chrome 远程调试",
					"pass",
					f"Google Chrome 已连接{product_text}",
					"远程调试连接正常。",
				)
			)

	if result.get("chrome"):
		selected_platforms = set(collection_options.get("platform_order", [])) if collection_options else {"boss"}
		if "boss" in selected_platforms:
			boss_tab = result.get("boss_tab")
			boss_url = boss_tab.get("url") if isinstance(boss_tab, dict) else None
			if isinstance(boss_url, str):
				url = boss_url
				if any(marker in url.lower() for marker in ("/login", "/user/", "signin")):
					checks.append(
						_check(
							"boss_login",
							"BOSS 直聘登录",
							"warning",
							"BOSS 直聘可能尚未登录",
							"请在已连接的 Google Chrome 中完成登录，再开始任务。",
							"browser",
						)
					)
				else:
					checks.append(
						_check(
							"boss_tab",
							"BOSS 直聘页面",
							"pass",
							"已发现 BOSS 直聘页面",
							"请确认该页面已登录招聘平台账号。",
						)
					)
			else:
				checks.append(
					_check(
						"boss_tab",
						"BOSS 直聘页面",
						"warning",
						"无法确认已打开的 BOSS 直聘页面" if boss_tab else "未发现已打开的 BOSS 直聘页面",
						"请在已连接的 Google Chrome 中打开 www.zhipin.com 并确认已经登录。",
						"browser",
					)
				)
		if "zhilian" in selected_platforms:
			zhilian_tab = result.get("zhilian_tab")
			page_state = result.get("zhilian_page") or {}
			state = str(page_state.get("status") or "unknown") if zhilian_tab else "missing"
			if state == "ready":
				checks.append(_check("zhilian_tab", "智联招聘页面", "pass", "智联搜索页可用，未发现登录墙", "采集不会点击投递或申请按钮。"))
			elif state == "login_required":
				checks.append(_check("zhilian_login", "智联招聘登录", "error", "智联页面要求登录", "请在已连接的 Google Chrome 中完成智联登录后重新检查。", "browser"))
			elif state == "blocked":
				checks.append(_check("zhilian_blocked", "智联页面状态", "error", "智联页面受到拦截", str(page_state.get("message") or "请人工处理验证码、频率限制或账号异常。"), "browser"))
			elif state == "missing":
				checks.append(_check("zhilian_tab", "智联招聘页面", "error", "未发现已打开的智联招聘页面", "请在已连接的 Google Chrome 中打开已登录的智联职位页后重新检查。", "browser"))
			else:
				checks.append(_check("zhilian_page", "智联页面结构", "error", "未识别到智联搜索页", str(page_state.get("message") or "请打开智联职位搜索页后重新检查。"), "browser"))
	return checks


def error_messages(checks: list[dict[str, str]]) -> list[str]:
	"""Return backward-compatible blocker messages from structured checks."""
	return [
		f"{check['message']}：{check['detail']}"
		for check in checks
		if check.get("status") == "error"
	]


def _configuration_checks(mode: str, config: dict, options: dict | None = None) -> list[dict[str, str]]:
	checks: list[dict[str, str]] = []
	if mode not in VALID_MODES:
		checks.append(
			_check(
				"task_mode",
				"任务模式",
				"error",
				f"不支持的任务模式：{mode}",
				"请刷新页面后重试。",
			)
		)
		return checks

	ai_required = mode in {"full", "rescore"} or (mode == "collect" and bool(options and options.get("auto_score")))
	if ai_required:
		resume_path = config.get("profile", {}).get("resume_path", "")
		# Upload writes an absolute path under data/resumes/; check that file directly.
		if not resume_path or not Path(str(resume_path)).is_file():
			checks.append(
				_check(
					"resume",
					"简历文件",
					"error",
					"尚未配置有效简历",
					"打开“配置 → 个人信息”，上传 .md、.docx 或 .pdf 简历。",
					"config",
				)
			)
		else:
			checks.append(_check("resume", "简历文件", "pass", "简历文件已就绪", Path(str(resume_path)).name))

	if mode in {"full", "collect"}:
		if options:
			platforms = options.get("platforms", {})
			keywords = [
				f"{platform}：{', '.join(value.get('keywords', []))}"
				for platform, value in platforms.items()
				if isinstance(value, dict) and value.get("keywords")
			]
		else:
			keywords = config.get("search", {}).get("keywords") or []
		if not keywords:
			checks.append(
				_check(
					"search_keywords",
					"搜索关键词",
					"error",
					"尚未填写搜索关键词",
					"打开“配置 → 搜索设置”，至少添加一个岗位关键词。",
					"config",
				)
			)
		else:
			checks.append(
				_check(
					"search_keywords",
					"搜索关键词",
					"pass",
					"搜索关键词已配置",
					"、".join(str(keyword) for keyword in keywords[:3]),
				)
			)
	return checks


def _check(
	check_id: str,
	title: str,
	status: str,
	message: str,
	detail: str,
	action: str = "",
) -> dict[str, str]:
	return {
		"id": check_id,
		"title": title,
		"status": status,
		"message": message,
		"detail": detail,
		"action": action,
	}
