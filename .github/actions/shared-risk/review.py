"""Check the four shared files without importing the application or executing PR code."""

import ast
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = "src/bosshunter/"
DB = ROOT + "db.py"
CONFIG = ROOT + "config.py"
PREFLIGHT = ROOT + "web/preflight.py"
DASHBOARD = ROOT + "web/frontend/src/pages/DashboardPage.tsx"
SHARED = (DB, CONFIG, PREFLIGHT, DASHBOARD)

# Only known low-risk scopes are eligible. Unknown scopes require two reviewers.
READ_ONLY = {"get_stats", "get_funnel_stats", "get_daily_activity", "get_top_companies",
             "get_recent_history", "query_jobs"}
SENSITIVE = re.compile(
    r"credential|api[_-]?key|password|secret|token|local_cli|bearer|cookie|resume|upload|export|"
    r"authorization|base_url|throttle|send|cooldown|confirm|deliver|quota|rate_limit|retry_task|"
    r"fetch\s*\(|requests\.|urlopen|subprocess|\b(?:exec|eval|__import__|print|open)\s*\(|"
    r"\b(?:alter|drop|delete|truncate|update|insert|replace|attach|pragma|create)\b|"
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


def scopes(source):
    result = {}
    for node in ast.parse(source).body:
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
        if SENSITIVE.search(text):
            return False
        if PREFLIGHT_CALL.fullmatch(text):
            return True
        return (re.fullmatch(r"setNotice\(.*\);?", text) is not None
                and not re.search(r"\w+\s*\(|=>|;.+|(?<![=])=(?!=)|\+\+|--", text[len("setNotice("):]))
    if text.startswith("#") and path != DB:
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
                return isinstance(ast.literal_eval(text.split(":", 1)[1].rstrip(",").strip()), (str, int, list))
            except (SyntaxError, ValueError):
                return False
        return text == "import time"
    return False


def needs_two(path, before, after, patch):
    """Inspect deleted lines in their original scope as well as added lines in the new scope."""
    if not before or not after or "\x00" in before + after:
        return True
    try:
        old, new = ({}, {}) if path == DASHBOARD else (scopes(before), scopes(after))
    except (SyntaxError, ValueError, RecursionError):
        return True
    hunks = re.findall(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", patch, re.M)
    if not hunks:
        return True
    for source, mapping, side in ((before, old, 0), (after, new, 2)):
        lines = source.split("\n")
        for hunk in hunks:
            start, count = int(hunk[side]), int(hunk[side + 1] or 1)
            for i in range(start, start + count):
                if not ordinary(path, mapping.get(i), lines[i - 1]):
                    return True
    return False


def sensitive_files(base, head):
    ancestor = git("merge-base", base, head).strip()
    result = []
    for path in SHARED:
        patch = git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "-U0", ancestor, head, "--", path)
        if not patch:
            continue
        if re.search(r"^(?:old mode|new mode|deleted file|new file|Binary files)", patch, re.M):
            result.append(path)
        elif needs_two(path, git("show", f"{ancestor}:{path}"), git("show", f"{head}:{path}"), patch):
            result.append(path)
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
    if pr["headRefOid"] != head:
        raise ValueError("Head changed during review")
    approvals = {
        r["author"]["login"] for r in nodes(pr["latestOpinionatedReviews"])
        if r["state"] == "APPROVED" and r["author"] and r["author"]["__typename"] == "User"
        and r["commit"] and r["commit"]["oid"] == head
    }
    reviewers = approvals.intersection(maintainers) - {pr["author"]["login"]}
    for item in nodes(pr["commits"]):
        commit = item["commit"]
        authors = {a["user"]["login"] for a in nodes(commit["authors"]) if a["user"]}
        if authors & reviewers and not clean_sync(commit["oid"], pr["baseRef"]["target"]["oid"]):
            reviewers -= authors
    return reviewers


QUERY = """
query($owner:String!, $name:String!, $number:Int!) {
  repository(owner:$owner, name:$name) {
    pullRequest(number:$number) {
      headRefOid
      baseRef { name target { oid } }
      author { login }
      latestOpinionatedReviews(first:100) {
        pageInfo { hasNextPage }
        nodes { state author { __typename login } commit { oid } }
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


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    pr = event["pull_request"]
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    if pr["base"]["ref"] != "main":
        raise ValueError("Expected main as the base branch")
    risky = sensitive_files(base, head)
    if not risky:
        print("共用文件未触发追加审批。仍须满足 GitHub 路径规则和人工风险复核。")
        return 0
    print("需要双审的共用文件", *risky)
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
    reviewers = eligible(current, head, roster(git("show", f"{tip}:MAINTAINERS.md")))
    print(f"当前提交独立批准人数 {len(reviewers)}/2。合并前仍需核对安全检查记录及参与编写者。")
    if len(reviewers) < 2:
        print("::error::请由两名未参与编写的正式维护者批准当前提交。提交或撤销审核后会重新检查。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
