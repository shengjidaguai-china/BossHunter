"""Check shared files without importing the application or executing PR code."""

import ast
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import subprocess
import sys

# CI uses an isolated directory containing only files from the trusted base.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundaries import evidence  # noqa: E402
from ordinary import ordinary_python  # noqa: E402

ROOT = "src/bosshunter/"
DB = ROOT + "db.py"
CONFIG = ROOT + "config.py"
PREFLIGHT = ROOT + "web/preflight.py"
CLI = ROOT + "main.py"
TASKS = ROOT + "web/tasks.py"
FRONTEND = ROOT + "web/frontend/src/"
DASHBOARD = FRONTEND + "pages/DashboardPage.tsx"
RECYCLE = FRONTEND + "components/dashboard/RecycleBinPanel.tsx"
RESUME = FRONTEND + "components/config/ResumeUploadSection.tsx"
WINDOWS = FRONTEND + "components/config/SendWindowsInput.tsx"
HOOKS = (FRONTEND + "hooks/useConfig.ts", FRONTEND + "hooks/useDashboard.ts")
PANELS = (DASHBOARD, RECYCLE, RESUME, WINDOWS, *HOOKS)
# Exact paths only. New files under protected directories still match the GitHub rules.
MIXED_PYTHON = tuple(ROOT + name for name in (
    "executor/monitor.py", "executor/sender.py",
    "browser/client.py", "browser/runtime/__init__.py",
    "ai/credentials.py", "ai/local_cli.py", "ai/resume.py",
    "pipeline.py", "web/server.py", "web/resume_info.py", "web/resume_upload.py", "job_export.py",
))
PROXY = ROOT + "browser/runtime/cdp-proxy.mjs"
LOCK = ROOT + "browser/ownership.py"
SHARED = (DB, CONFIG, PREFLIGHT, CLI, TASKS, *PANELS, *MIXED_PYTHON, PROXY, LOCK)

# Only proven ordinary changes can skip the manual risk classification.
READ_ONLY = {"get_stats", "get_funnel_stats", "get_daily_activity", "get_top_companies",
             "get_recent_history", "query_jobs"}
SENSITIVE = re.compile(
    r"credential|api[_-]?key|password|secret|token|local_cli|bearer|cookie|resume|upload|export|"
    r"authorization|base_url|throttle|send|cooldown|confirm|deliver|quota|rate_limit|retry_task|"
    r"fetch\s*\(|requests\.|urlopen|subprocess|\b(?:exec|eval|__import__|print|open)\s*\(|"
    r"\b(?:alter|drop|delete|truncate|update|insert|replace|attach|detach|vacuum|reindex|pragma|create)\b|"
    r"\b(?:executescript|executemany|commit|rollback)\s*\(|"
    r"密钥|凭据|验证码|永久删除|批量删除|自动发送|确认投递|附件|简历", re.I,
)
CONFIG_KEYS = re.compile(r"""["'](?:hr_active_\w+|min_hr_active|keywords|cities|sort|city_codes|salary_\w+)["']\s*:""")
PREFLIGHT_CALL = re.compile(r"(?:const \w+ = )?await runPreflight\(preflightMode\);?")
RETRY_LINE = re.compile(
    r'try:|except (?:PermissionError|OSError)(?: as \w+)?:|for attempt in range\(\d{1,2}\):|'
    r'if (?:getattr\(exc, "winerror", None\) not in \{[0-9, ]+\} or )?attempt == \d{1,2}:|'
    r'raise|break|time\.sleep\((?:min\()?[\d.+*, ()-]*(?:attempt[\d.+*, ()-]*)?\)|'
    r'temporary_path = None|text = f\.read\(\)|content = yaml\.safe_load\((?:text|f)\) or \{\}'
)


def git(*args):
    return subprocess.check_output(["git", *args]).decode("utf-8")


def scopes(tree):
    result = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            name = node.name
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name = node.target.id
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        else:
            continue
        for i in range(node.lineno, node.end_lineno + 1):
            result[i] = name
    return result


def ordinary(path, scope, line):
    text = line.strip()
    if not text:
        return True
    if path == DASHBOARD:
        if re.fullmatch(r"""setNotice\((?:'[^'\\]*'|"[^"\\]*")\);?""", text):
            return True
        if SENSITIVE.search(text):
            return False
        if PREFLIGHT_CALL.fullmatch(text):
            return True
        return (re.fullmatch(r"setNotice\(.*\);?", text) is not None
                and not re.search(r"\w+\s*\(|=>|;.+|(?<![=])=(?!=)|\+\+|--", text[len("setNotice("):]))
    if text.startswith("#"):
        return True
    # Atomic file replacement is not SQL REPLACE. Only allow the original destination.
    if path == CONFIG and scope == "_write_yaml_atomic" and text == "os.replace(temporary_path, path)":
        return True
    if SENSITIVE.search(text):
        return False
    if path == DB:
        # Limit calls in reporting changes to read-only helpers and SQL expressions.
        calls = re.findall(r"\b(\w+)\s*\(", text.lower())
        safe_calls = {"execute", "fetchone", "fetchall", "len", "sum", "min", "max", "round",
                      "count", "avg", "date", "datetime", "strftime", "coalesce", "in", "cast",
                      "int", "float", "str", "dict", "get", "range", "list", "tuple", "abs"}
        return scope in READ_ONLY and set(calls) <= safe_calls
    if path == PREFLIGHT:
        if scope not in {"check_browser_connection", "_python_runtime_checks", "_collection_city_checks"}:
            return False
        if text.startswith("elif any("):
            return bool(re.fullmatch(r'elif any\("[^"]+" in error for error in errors\):', text))
        if not text.startswith(("message = ", "detail = ")):
            return False
        # Allow plain messages and the local diagnostic address, not arbitrary expressions.
        expr = text.split(" = ", 1)[1].replace("{result.get('runtime_url') or '未知'}", "")
        try:
            value = ast.parse(expr, mode="eval").body
        except SyntaxError:
            return False
        return (isinstance(value, ast.Constant) and isinstance(value.value, str)
                or isinstance(value, ast.JoinedStr) and all(isinstance(v, ast.Constant) for v in value.values))
    if path == CONFIG:
        if scope in {"_write_yaml_atomic", "_load_yaml_mapping"}:
            return RETRY_LINE.fullmatch(text) is not None
        if scope == "CITY_CODES":
            return bool(re.fullmatch(r"""["'][^"']+["']:\s*["']\d+["'],?""", text))
        if scope == "DEFAULTS" and CONFIG_KEYS.match(text):
            try:
                key, raw = text.split(":", 1)
                value = ast.literal_eval(raw.rstrip(",").strip())
                if ast.literal_eval(key.strip()) == "city_codes":
                    return isinstance(value, dict) and all(
                        isinstance(city, str) and city.strip() and isinstance(code, str)
                        and re.fullmatch(r"[0-9]+", code) for city, code in value.items()
                    )
                return isinstance(value, (str, int, list))
            except (SyntaxError, ValueError):
                return False
        return text == "import time"
    return False


def dashboard_flow(source):
    # Changing the feedback text or capturing a result must not move or remove a check.
    flow = []
    for line in source.splitlines():
        text = line.strip()
        if not text or re.fullmatch(r"setNotice\(.*\);?", text):
            continue
        if PREFLIGHT_CALL.fullmatch(text):
            line = line[:len(line) - len(line.lstrip())] + "await runPreflight(preflightMode)"
        flow.append(line)
    return flow


def python_behavior(path, tree):
    """Mask only literal help text and display names. Keep every key, option and expression."""
    def mask(value):
        if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value.strip():
            value.value = "<label>"

    for node in tree.body:
        if path == CLI and isinstance(node, ast.FunctionDef) and node.name in {"cli", "scrape", "score", "status"}:
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and ast.unparse(dec.func) == "click.option":
                    for keyword in dec.keywords:
                        if keyword.arg == "help":
                            mask(keyword.value)
        if (path == PREFLIGHT and isinstance(node, ast.FunctionDef)
                and node.name in {"check_browser_connection", "_python_runtime_checks", "_collection_city_checks"}):
            for call in ast.walk(node):
                if isinstance(call, ast.Call) and ast.unparse(call.func) == "_check":
                    # Display title, message and detail. Preserve the check ID, outcome and remediation.
                    for index in (1, 3, 4):
                        if index < len(call.args):
                            mask(call.args[index])
        if (path == TASKS and isinstance(node, ast.Assign) and len(node.targets) == 1
                and ast.unparse(node.targets[0]) == "MODE_LABELS" and isinstance(node.value, ast.Dict)):
            for key, value in zip(node.value.keys, node.value.values):
                if isinstance(key, ast.Constant) and key.value in {"collect", "score", "rescore", "greet", "monitor"}:
                    mask(value)
    return ast.dump(tree)


@lru_cache(maxsize=1)
def frontend_result(path, before, after):
    # In CI both the parser and this helper live outside the checkout. No PR imports or API token.
    helper = Path(__file__).with_name("presentation.cjs").resolve()
    result = subprocess.run(
        ["node", str(helper)], input=json.dumps([Path(path).name, before, after]), text=True,
        capture_output=True, timeout=15, cwd=helper.parent,
        env={k: os.environ[k] for k in ("PATH", "REVIEW_TYPESCRIPT") if k in os.environ},
    )
    if result.returncode:
        raise RuntimeError("无法解析前端或代理差异，请核对源文件及可信解析器。")
    status = result.stdout.strip()
    if status not in {"display", "review", "sensitive", "invalid"}:
        raise ValueError("检查结果不完整，请重新运行。")
    return status


def config_operations(tree):
    """Preserve reads and atomic saves, including the final failure of any retry loop."""
    operations = []
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        if fn.name == "_load_yaml_mapping":
            # Parse the open file once, or read it once and parse its text after closing.
            blocks = [(i, stmt) for i, stmt in enumerate(fn.body) if isinstance(stmt, ast.With)]
            if len(blocks) != 1:
                raise ValueError("Unrecognized configuration read")
            index, block = blocks[0]
            body = [ast.unparse(stmt) for stmt in block.body]
            calls = [ast.unparse(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)]
            direct = body == ["content = yaml.safe_load(f) or {}"] and "f.read" not in calls
            buffered = (body == ["text = f.read()"] and calls.count("f.read") == 1
                        and index + 1 < len(fn.body)
                        and ast.unparse(fn.body[index + 1]) == "content = yaml.safe_load(text) or {}")
            if calls.count("yaml.safe_load") != 1 or not (direct or buffered):
                raise ValueError("Read the file exactly once before closing it")
            operations.append("read")
        if fn.name != "_write_yaml_atomic":
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "os.replace":
                operations.append(ast.unparse(node))
            if not isinstance(node, ast.For) or ast.unparse(node.target) != "attempt":
                continue
            limit = re.fullmatch(r"range\(([1-9]\d?)\)", ast.unparse(node.iter))
            if not limit or len(node.body) != 1 or not isinstance(node.body[0], ast.Try):
                raise ValueError("Unrecognized retry loop")
            attempt = node.body[0]
            if [ast.unparse(stmt) for stmt in attempt.body] != [
                "os.replace(temporary_path, path)", "temporary_path = None", "break"
            ] or len(attempt.handlers) != 1:
                raise ValueError("Changed atomic save")
            handler = attempt.handlers[0].body
            if (len(handler) != 2 or not isinstance(handler[0], ast.If) or handler[0].orelse
                    or not ast.unparse(handler[1]).startswith("time.sleep(")
                    or not ast.unparse(handler[0].test).endswith(f"attempt == {int(limit[1]) - 1}")
                    or [ast.unparse(stmt) for stmt in handler[0].body] != ["raise"]):
                raise ValueError("Final failure must be raised")
    return operations


def report_scopes(tree):
    """Only allow changes within direct, literal reporting queries, not SQL variables."""
    result = {}
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name not in READ_ONLY:
            continue
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call) or ast.unparse(node.func) != "conn.execute":
                continue
            sql = node.args[0] if node.args else None
            if (isinstance(sql, ast.Constant) and isinstance(sql.value, str)
                    and re.match(r"\s*SELECT\b", sql.value, re.I)
                    and ";" not in sql.value.strip().removesuffix(";")
                    and not SENSITIVE.search(sql.value)):
                result.update(dict.fromkeys(range(node.lineno, node.end_lineno + 1), fn.name))
        # A conditional containing only these reports may move with its queries.
        for node in ast.walk(fn):
            if (isinstance(node, ast.If) and not node.orelse and isinstance(node.test, ast.Name)
                    and all(isinstance(stmt, ast.Assign) and stmt.lineno in result for stmt in node.body)):
                result[node.lineno] = fn.name
    return result


def requires_review(path, before, after, patch):
    """Inspect deleted lines in their original scope as well as added lines in the new scope."""
    hunks = re.findall(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", patch, re.M)
    if not before or not after or "\x00" in before + after or not hunks:
        return True
    try:
        if path == PROXY:
            return True
        if path in PANELS:
            if path != DASHBOARD or dashboard_flow(before) != dashboard_flow(after):
                return frontend_result(path, before, after) != "display"
            old, new = {}, {}
        else:
            left, right = ast.parse(before.encode()), ast.parse(after.encode())
            if ordinary_python(path.removeprefix(ROOT), left, right):
                return False
            if path in MIXED_PYTHON:
                return True
            if path in (CLI, TASKS, PREFLIGHT):
                if python_behavior(path, left) == python_behavior(path, right):
                    return False
                if path != PREFLIGHT:
                    return True
            if path == CONFIG and config_operations(left) != config_operations(right):
                return True
            classify = report_scopes if path == DB else scopes
            old, new = classify(left), classify(right)
    except (SyntaxError, ValueError, RecursionError):
        return True
    for source, mapping, side in ((before, old, 0), (after, new, 2)):
        lines = source.split("\n")
        for hunk in hunks:
            start, count = int(hunk[side]), int(hunk[side + 1] or 1)
            for i in range(start, start + count):
                if not ordinary(path, mapping.get(i), lines[i - 1]):
                    return True
    return False


def review_files(base, head):
    ancestor = git("merge-base", base, head).strip()
    result = {}
    for path in SHARED:
        patch = git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "-U0", ancestor, head, "--", path)
        if not patch:
            continue
        if re.search(r"^(?:old mode|new mode|deleted file|new file|Binary files)", patch, re.M):
            result[path] = "共用入口新增、删除、替换或文件权限变化"
        elif path == RECYCLE and git("diff", "--no-renames", "--name-only", ancestor, head, "--",
                                    FRONTEND + "lib/status.ts", FRONTEND + "lib/serverTimestamp.ts"):
            # A formatter is only trusted when its implementation is unchanged.
            result[path] = "回收站操作与其格式化依赖同时改变"
        else:
            before, after = git("show", f"{ancestor}:{path}"), git("show", f"{head}:{path}")
            if not requires_review(path, before, after, patch):
                print("仅识别到展示、文案或已核对的非敏感改动", path)
            elif path.endswith(".py"):
                result[path] = evidence(path, before, after)
            else:
                status = frontend_result(path, before, after)
                if status == "invalid":
                    raise ValueError(f"无法解析 {path}，请修正源文件后重新检查。")
                result[path] = "浏览器代理控制或前端敏感操作" if status == "sensitive" else None
    return result


def roster(markdown):
    section = markdown.split("## 现任维护者\n", 1)[1].split("\n## ", 1)[0]
    return set(re.findall(r"^\| \[@([A-Za-z0-9-]+)\].*\| 在任", section, re.M))


def nodes(connection):
    if connection["pageInfo"]["hasNextPage"]:
        raise ValueError("Incomplete review or authorship data. Manual verification required.")
    return connection["nodes"]


def clean_sync(oid, base):
    """Ignore only exact automatic merges of main into the PR, never conflict edits."""
    parents = git("rev-list", "--parents", "-n", "1", oid).split()[1:]
    if len(parents) != 2:
        return False
    if subprocess.run(["git", "merge-base", "--is-ancestor", parents[1], base]).returncode != 0:
        return False
    merged = subprocess.run(["git", "merge-tree", "--write-tree", *parents], capture_output=True, text=True)
    return merged.returncode == 0 and merged.stdout.strip() == git("rev-parse", f"{oid}^{{tree}}").strip()


def eligible(pr, head, maintainers):
    """Return distinct approvers and the subset independent of the implementation."""
    if pr["headRefOid"] != head:
        raise ValueError("Head changed during review")
    approvals = {
        r["author"]["login"] for r in nodes(pr["latestOpinionatedReviews"])
        if r["state"] == "APPROVED" and r["author"] and r["author"]["__typename"] == "User"
        and r["commit"] and r["commit"]["oid"] == head
    }
    author = (pr["author"] or {}).get("login")
    if not author:
        raise ValueError("无法确认 PR 作者，暂停计票。请先核对作者身份。")
    reviewers = approvals.intersection(maintainers) - {author}
    independent = reviewers.copy()
    unknown = []
    for item in nodes(pr["commits"]):
        commit = item["commit"]
        actors = nodes(commit["authors"])
        authors = {a["user"]["login"] for a in actors if a["user"]}
        unlinked = not actors or any(not a["user"] for a in actors)
        if not unlinked and authors.isdisjoint(independent):
            continue
        if clean_sync(commit["oid"], pr["baseRef"]["target"]["oid"]):
            continue
        independent -= authors
        if unlinked:
            unknown.append(commit["oid"][:8])
    if unknown:
        print("::warning::以下提交存在未关联账号的作者，合并人须人工核对独立复核人未参与这些提交。提交为 "
              + ", ".join(unknown))
    return reviewers, independent


def meets_double_review(reviewers, independent):
    return len(reviewers) >= 2 and bool(independent)


QUERY = """
query($owner:String!, $name:String!, $number:Int!) {
  repository(owner:$owner, name:$name) {
    pullRequest(number:$number) {
      headRefOid
      baseRef { name target { oid } }
      author { login }
      latestOpinionatedReviews(first:100) {
        pageInfo { hasNextPage }
        nodes { state body author { __typename login } commit { oid } }
      }
      commits(first:100) {
        pageInfo { hasNextPage }
        nodes { commit { oid authors(first:20) {
          pageInfo { hasNextPage }
          nodes { user { login } }
        } } }
      }
    }
  }
}
"""


def decision(pr, head, maintainers, findings):
    reviewers, independent = eligible(pr, head, maintainers)
    reviews = nodes(pr["latestOpinionatedReviews"])
    if any(r["state"] == "CHANGES_REQUESTED" and r["author"]
           and r["author"]["login"] in maintainers for r in reviews):
        return False, "仍有维护者要求修改，请先处理。"
    if meets_double_review(reviewers, independent):
        return True, "两位维护者已批准，包含独立复核。"
    # Use the current formal approval itself. A comment, label or an earlier
    # commit cannot provide the risk assessment for a different revision.
    signed = [r.get("body") or "" for r in reviews
              if r["state"] == "APPROVED" and r["commit"] and r["commit"]["oid"] == head
              and r["author"] and r["author"]["__typename"] == "User"
              and r["author"]["login"] in independent]
    if any(findings.values()) or any(re.match(r"高风险[：:]", body) for body in signed):
        return False, "高风险改动须两位在任维护者批准，其中至少一人未参与编写。"
    if signed and any(not nodes(item["commit"]["authors"]) or any(
            not actor["user"] for actor in nodes(item["commit"]["authors"])) for item in nodes(pr["commits"])):
        return False, "存在无法关联的提交作者，请先核对独立复核资格。"
    if any(re.match(r"普通复核[：:][ \t]*\S", body) for body in signed):
        return True, "一位独立维护者已核对完整改动并说明普通风险依据。"
    return False, ("待一人核实实际影响。若属普通改动，请独立维护者在当前版本的批准首行写"
                   "“普通复核：”并具体说明改动和未触及的风险。无需另找一人。")


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    pr = event["pull_request"]
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    if pr["base"]["ref"] != "main":
        raise ValueError("Expected main as the base branch")
    findings = review_files(base, head)
    if not findings:
        print("共用文件未触发追加审批。仍须满足 GitHub 路径规则和人工风险复核。")
        return 0
    for path, reason in findings.items():
        print(path, reason or "需维护者按实际影响判定")
    owner, name = os.environ["GITHUB_REPOSITORY"].split("/")
    response = subprocess.check_output([
        "gh", "api", "graphql", "-f", "query=" + QUERY, "-f", "owner=" + owner,
        "-f", "name=" + name, "-F", f"number={int(pr['number'])}"
    ])
    payload = json.loads(response)
    if payload.get("errors"):
        raise ValueError("Review data unavailable")
    current = payload["data"]["repository"]["pullRequest"]
    if current["baseRef"]["name"] != "main":
        raise ValueError("Base changed. Sync with main before review.")
    tip = current["baseRef"]["target"]["oid"]
    passed, message = decision(current, head, roster(git("show", f"{tip}:MAINTAINERS.md")), findings)
    print(("" if passed else "::error::") + message)
    return 0 if passed else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as exc:
        print(f"::error::{exc}")
        sys.exit(1)
