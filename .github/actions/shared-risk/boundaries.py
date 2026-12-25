"""Positive evidence of a protected operation, separate from the ordinary-change fast path."""

import ast
from collections import Counter
import re

# Keep both sides of a change. Removing a guard is as important as adding a new sink.
# Match executable entry points and operations, not filenames, labels or a PR's description.
ENTRIES = {
    "发送、收件人或人工确认": """
        send confirm send_greetings _send_greeting_once _send_message_in_chat _deliver_resume_to_chat
        _check_boss_replies _handle_conversation _match_conversation_to_job _check_follow_ups
        _execute_deliver _execute_deliver_batch _queue_active_delivery _queue_monitor_delivery
        api_workbench_deliver api_job_mark_resume_sent api_job_outreach_resume_review
        api_history_resume_retry count_sent_today validate_config_send_windows
        _record_monitor_risk _monitor_safety_guard _execute_recontact api_start_recontact
    """,
    "凭据、授权或数据接收方": """
        credentials_path_for save_credentials load_credentials _key_env_names _base_url_env_names
        get_ai_api_key get_ai_base_url get_anthropic_api_key build_anthropic_client_kwargs
        _redact_config_for_response _sanitize_config_for_write _config_download_payload
        _merge_config_post api_local_ai_authorize api_local_ai_revoke
        ensure_resume_markdown_file generate_tailored_resume _generate_auto_reply
    """,
    "文件、会话或访问控制": """
        _serve_static _restrict_agent_to_local_requests _restrict_api_to_local_requests
        _reject_cross_site_mutations _is_formula_like _safe_hyperlink_target safe_resume_filename
        _resume_html _save_resume_artifacts _render_pdf_via_cdp _render_png_via_cdp
        api_resume_delete api_jobs_soft_delete api_jobs_permanent_delete api_jobs_restore
        _open_conversation _is_boss_chat_url check_browser_connection get_runtime_url _runtime_env _find_available_runtime_port
        _switch_runtime_port is_bosshunter_runtime activate_tab _open_lock_file
    """,
}
SCOPE = {name: reason for reason, names in ENTRIES.items() for name in names.split()}
CALL = re.compile(
    r"send(?:_\w+|[A-Z]\w*)?|deliver(?:_\w+|[A-Z]\w*)?|submit_checked_message|"
    r"(?:permanent_)?delete_\w+|unlink|rmtree|chmod|chown|save_credentials|"
    r"set_header|urlopen|exec|eval|Popen|start_task|validate_config_send_windows|"
    r"(?:os\.(?:replace|remove|system)|(?:subprocess|requests|httpx)\.\w+)"
)
SQL = re.compile(r"\b(?:(?:ALTER|DROP|CREATE|TRUNCATE)\s+(?:TABLE|INDEX|TRIGGER)|DELETE\s+FROM|VACUUM)\b", re.I)
PROTECTED_FIELDS = {"api_key", "auth_token", "base_url", "local_cli_grant", "send_windows",
                    "daily_limit", "enable_port_guard", "api_key_env", "authorization"}


def protected_key(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.lower() in PROTECTED_FIELDS


def protected_operations(source):
    """Compare ASTs so moving lines, comments and formatting do not create new risk."""
    tree = ast.parse(source.encode())
    operations = Counter()
    for node in ast.walk(tree):
        reason = None
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            reason = SCOPE.get(node.name)
            if node.name.startswith("_migrate"):
                reason = "数据库迁移"
        elif isinstance(node, ast.Call):
            target = ast.unparse(node.func)
            if CALL.fullmatch(target) or CALL.fullmatch(target.split(".")[-1]):
                reason = "发送、文件、外部请求或权限操作"
            elif target.endswith((".execute", ".executescript", ".executemany")) and SQL.search(ast.unparse(node)):
                reason = "数据删除或迁移"
        elif isinstance(node, ast.Dict):
            # Compare individual values. A new filter alongside an unchanged key is independent.
            for key, value in zip(node.keys, node.values):
                if protected_key(key) or (isinstance(key, ast.Constant) and key.value == "deliver"):
                    operations["授权、凭据或发送配置", key.value, ast.dump(value)] += 1
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete, ast.Return)):
            if any(isinstance(part, ast.Subscript) and protected_key(part.slice) for part in ast.walk(node)):
                reason = "授权、凭据或发送配置"
        if reason:
            operations[reason, ast.dump(node)] += 1
    return operations


def cleanup_only(before, after):
    """Allow adding finally around existing release calls, keeping the lock protocol intact."""
    tree = ast.parse(after.encode())

    class UnwrapCleanup(ast.NodeTransformer):
        def visit_Try(self, node):
            self.generic_visit(node)
            if (not node.handlers and not node.orelse and len(node.finalbody) == 1
                    and ast.unparse(node.finalbody[0]) in {"stream.close()", "_thread_lock.release()"}):
                return node.body + node.finalbody
            return node

    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name == "browser_execution":
            block = fn.body[-1]
            if isinstance(block, ast.Try):
                cleanup = ast.Module(body=block.finalbody, type_ignores=[])
                block.finalbody = UnwrapCleanup().visit(cleanup).body
    return ast.dump(tree) == ast.dump(ast.parse(before.encode()))


def evidence(path, before, after):
    """Return a concrete reason, or None when a human needs to classify the diff."""
    if path.endswith("browser/ownership.py") and not cleanup_only(before, after):
        return "浏览器互斥和文件锁"
    old, new = protected_operations(before), protected_operations(after)
    return next((item[0] for item in (old - new) + (new - old)), None)
