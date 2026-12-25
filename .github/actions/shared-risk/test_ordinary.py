"""One vote for a local repair, two if the same edit also changes a protected operation."""

import unittest

import review
from test_review import risky


class LocalChanges(unittest.TestCase):
    def verify(self, path, before, after, *mixed):
        path = review.ROOT + path
        self.assertIn(path, review.SHARED)
        self.assertFalse(risky(path, before, after), path)
        for change in (*mixed, after + "send()\n"):
            self.assertTrue(risky(path, before, change), change)

    def test_all_mixed_python_files_keep_controls(self):
        for path in review.MIXED_PYTHON:
            with self.subTest(path=path):
                before = "if authorized():\n    process(row)\n"
                self.assertFalse(risky(path, before, "# 更新说明\n" + before))
                for edit in ("process(row)\n", "x = (", "", before + "delete(row)\n", before.replace("row", "secret")):
                    self.assertTrue(risky(path, before, edit))

    def test_output_escape_cannot_change_data_or_send(self):
        before = 'console.print(f"[dim]{name}[/dim]")\nsend(name)\n'
        after = 'from rich.markup import escape\n' + before.replace("{name}", "{escape(str(name))}")
        for name in ("executor/sender.py", "executor/monitor.py"):
            self.verify(name, before, after, after.replace("str(name)", "str(key)"),
                        after.replace("send(name)", "send(escape(name))"), after.replace("markup", "other"))

    def test_label_and_status(self):
        old = 'console.print("[dim]正在加载[/dim]")\n'
        self.verify("pipeline.py", old, old.replace("正在加载", "读取中"), old.replace("正在加载", "确认投递？"),
                    old.replace("dim", "red"), old.replace("正在加载", "[link=https://x]跳转[/link]"))

    def test_output_column_is_not_the_exported_field_or_formula_guard(self):
        old = "EXPORT_COLUMNS = [('职位', 'title')]\nprotect(value)\n"
        new = old.replace("职位", "岗位名称")
        self.verify("job_export.py", old, new, new.replace("title", "token"), new.replace("岗位名称", "=A1"),
                    new.replace("protect(value)", "value"))

    def test_time_and_size_formats(self):
        old = """def format_uploaded_at(mtime):
    return time.strftime("%Y-%m-%d", time.localtime(mtime))
def format_file_size(size):
    return f"{size} B"
"""
        new = old.replace("%Y-%m-%d", "%Y/%m/%d").replace(" B", " 字节")
        self.verify("web/resume_info.py", old, new, new.replace("localtime", "gmtime"), new.replace("{size}", "{key}"))

    def test_table_preserves_cell_contents(self):
        old = """def _table_to_markdown(table):
    for cell in table:
        if cell_text:
            cells.append(cell_text)
    if cells:
        emit(cells)
"""
        new = old.replace("if cell_text:\n            ", "").replace("if cells:", "if any(cells):")
        self.verify("web/resume_upload.py", old, new, new.replace("append(cell_text)", "append(other)"))

    def test_bounded_read_only_parameters(self):
        old = """def api_activity():
    days = int(request.params.get('days', 7))
    return history(days)
"""
        new = """def api_activity():
    try:
        days = _integer_param('days', 7, minimum=1, maximum=90)
    except ValueError as exc:
        return _json_response({'error': str(exc)}, 400)
    return history(days)
"""
        for change in ("7, minimum=0, maximum=100000", "8, minimum=1, maximum=90"):
            self.verify("web/server.py", old, new, new.replace("7, minimum=1, maximum=90", change),
                        new.replace("400", "200"), new.replace("history(days)", "history(token)"))
        self.assertTrue(risky(review.ROOT + "web/server.py", old.replace("activity", "send"),
                              new.replace("activity", "send")))

    def test_health_shape_preserves_host_and_check(self):
        old = """def runtime_health():
    if response.status_code == 200:
        return response.json()
"""
        new = old.replace("return response.json()", "data = response.json()\n        return data if isinstance(data, dict) else None")
        self.verify("browser/runtime/__init__.py", old, new, new.replace("200", "403"), new.replace("None", "True"))
        old = 'def health(self):\n    return self._get_json("/health", timeout=3)\n'
        new = old.replace("return self", "data = self") + "    return data if isinstance(data, dict) else None\n"
        self.verify("browser/client.py", old, new, new.replace('"/health"', '"/targets"'), new.replace("=3", "=90"))

    def test_model_pagination_preserves_calls(self):
        old = "def list_ai_models():\n    while True:\n        fetch(url, key)\n"
        new = old.replace("while True:", "max_pages = 20\n    for _page in range(max_pages):")
        new += "    raise AIRequestError('invalid_response', 'too many pages')\n"
        self.verify("ai/credentials.py", old, new, new.replace("url", "other"), new.replace("20", "2000"),
                    new.replace("'too many pages'", "key"), new.replace("key", "_page"))

    def test_response_guards_cannot_change_credential_handling(self):
        old = """def call_openai_compatible_text():
    for mode in modes:
        response = fetch(url, key)
        payload_data = response.json()
        choices = payload_data.get('choices', []) if isinstance(payload_data, dict) else []
        if not choices:
            if isinstance(payload_data, dict):
                handle(payload_data)
            continue
"""
        new = old[:old.index("        payload_data")] + """        try:
            payload_data = response.json()
        except ValueError:
            raise AIRequestError('invalid_response', 'invalid JSON') from None
        if not isinstance(payload_data, dict):
            raise AIRequestError('invalid_response', 'expected object')
        choices = payload_data.get('choices', [])
        if not isinstance(choices, list):
            raise AIRequestError('invalid_response', 'expected list')
        if not choices:
            handle(payload_data)
            continue
"""
        self.verify("ai/credentials.py", old, new, new.replace("key", "secret"), new.replace("list)", "tuple)"),
                    new.replace("handle(payload_data)", "handle(key)"), new.replace(" from None", ""))
        self.assertTrue(risky(review.ROOT + "ai/credentials.py", new, old))

    def test_input_validation_preserves_modes_defaults_and_save(self):
        old = """def _validate_ai_provider(config):
    if auth_mode not in {"api_key", "none"}:
        raise ValueError("unsupported")
"""
        new = old.replace("if auth_mode", "if not isinstance(auth_mode, str) or auth_mode")
        self.verify("config.py", old, new, new.replace("api_key", "other"), new.replace(" or ", " and "))
        old = "def api_config_post():\n    profile = data.get('profile', {})\n    _write_config(data)\n"
        new = old.replace("    _write_config", """    if not isinstance(profile, dict):
        return _json_response({"error": "配置格式异常"}, 400)
    for field in ("salary_min", "salary_max"):
        value = profile.get(field, 0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return _json_response({"error": f"{field} 必须是数字"}, 400)
    _write_config""")
        self.verify("web/server.py", old, new, new.replace("400", "200"), new.replace("salary_max", "token"),
                    new.replace("_write_config(data)", "_write_config(profile)"))

    def test_nested_city_codes_only_accept_literal_numeric_codes(self):
        old = 'DEFAULTS = {\n    "search": {\n        "city_codes": {},\n    },\n}\n'
        new = old.replace("{}", '{"上海": "020000"}')
        self.verify("config.py", old, new, new.replace("020000", "123&extra=1"),
                    new.replace('"020000"', "read_key()"), new.replace("city_codes", "auth_mode"))

    def test_provider_defaults_and_removed_keys(self):
        old = """def load_config():
    preset = AI_SERVICE_PRESETS.get(cfg['ai'].get('service'), {})
    if 'model' not in (user_cfg.get('ai') or {}):
        load_model()
    if 'provider' not in (user_cfg.get('ai') or {}):
        load_provider()
"""
        new = old.replace("    preset = AI_SERVICE_PRESETS.get(cfg['ai'].get('service'), {})", """    user_ai = user_cfg.get('ai') if isinstance(user_cfg.get('ai'), dict) else {}
    service = cfg['ai'].get('service')
    preset = AI_SERVICE_PRESETS.get(service, {}) if isinstance(service, str) else {}""")
        new = new.replace("(user_cfg.get('ai') or {})", "user_ai")
        self.verify("config.py", old, new, new.replace("load_provider()", "load_other()"),
                    new.replace("get(service, {})", "get('other', {})"))
        old = "def remove_retired_collection_settings():\n    search.pop('target_count', None)\n"
        new = old.replace("    search.pop", "    if isinstance(search, dict):\n        search.pop")
        self.verify("config.py", old, new, new.replace("target_count", "profile"))

    def test_early_rejection_must_preserve_save_and_never_return_a_secret(self):
        old = "def _sanitize_config_for_write():\n    save(data)\n"
        new = old.replace("    save", """    for field in ("service", "provider", "auth_mode", "token_limit_field"):
        if field in ai_cfg and ai_cfg[field] is not None and not isinstance(ai_cfg[field], str):
            raise ValueError("必须是文本")
    save""")
        self.verify("web/server.py", old, new, new.replace('"必须是文本"', "secret"),
                    new.replace("save(data)", "save(ai_cfg)"))

    def test_hook_formatting_preserves_automatic_semicolon_insertion(self):
        old = "function f() { return fetch(url) }"
        self.assertFalse(risky(review.HOOKS[0], old, "function f(){return fetch(url)}"))
        self.assertTrue(risky(review.HOOKS[0], old, "function f(){return\nfetch(url)}"))

    def test_hook_messages_preserve_severity_conditions_and_controls(self):
        for path in review.HOOKS:
            old = "setError(slow ? '超时' : '失败')\nsetMessage({ type: 'error', text: data.error || '失败' })\n"
            new = old.replace("失败", "请重试")
            self.assertFalse(risky(path, old, new))
            for edit in (new.replace("slow", "send()"), new.replace("'error'", "'success'"), new + "confirm()\n",
                         new.replace("data.error", "data.token"), new.replace("'请重试'", "''")):
                self.assertTrue(risky(path, old, edit))


class ReviewPaths(unittest.TestCase):
    def test_ordered_exclusions_and_later_reinclusion(self):
        from check_paths import matches

        names = {"a/b.py", "a/c.py", "a/deeper/file.py", "a/d.md"}
        patterns = ["a/**", "!a/b.py", "!a/*.md"]
        self.assertEqual(matches(patterns, names), {"a/c.py", "a/deeper/file.py"})
        self.assertIn("a/b.py", matches(patterns + ["a/b.py"], names))

    def test_duplicate_rule_and_lost_protection_are_both_reported(self):
        from check_paths import inspect_rules, PROTECTED

        paths = sorted(PROTECTED)
        rules = [{"type": "pull_request", "ruleset_id": 1, "parameters": {"required_reviewers": [
            {"minimum_approvals": 2, "file_patterns": paths},
            {"minimum_approvals": 1, "file_patterns": ["**"]},
        ]}}]
        self.assertEqual(inspect_rules(rules), [])
        paths.remove("GOVERNANCE.md")
        paths.append(review.CLI)
        problems = inspect_rules(rules)
        self.assertEqual(len(problems), 2)
        self.assertTrue(any(review.CLI in p for p in problems))
        self.assertTrue(any("GOVERNANCE.md" in p for p in problems))
