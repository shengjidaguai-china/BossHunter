"""Read effective main rules from stdin. No repository writes or PR checkout required."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from review import ROOT, SHARED  # noqa: E402

# Review shared files by content. Keep dedicated sensitive and future entry points protected.
ORDINARY = set(SHARED) | {
    "scripts/dist/README_MACOS.txt", "scripts/dist/README_WINDOWS.txt",
    ROOT + "browser/runtime/site-patterns/zhipin.com.md",
}
PROTECTED = {
    ".github/workflows/shared-risk.yml", ".github/actions/shared-risk/review.py",
    ".github/CODEOWNERS", "GOVERNANCE.md", "MAINTAINERS.md", "pyproject.toml",
    "scripts/dist/start_windows.ps1", "scripts/macos/install_launcher.command",
    ROOT + "executor/new.py", ROOT + "browser/runtime/new.mjs", ROOT + "browser/new.py",
    ROOT + "collection/capabilities.py", ROOT + "throttle.py", ROOT + "platform_safety.py",
    ROOT + "migrations/new.sql", ROOT + "web/resume_original.py", ROOT + "ui/confirm.py",
    ROOT + "cancellation.py", ROOT + "web/frontend/package-lock.json",
    ROOT + "web/frontend/src/components/dashboard/NewConfirmDialog.tsx",
}


def matches(patterns, paths):
    # Required-reviewer patterns use ordered gitignore rules. Use Git itself, in a clean
    # temporary repository, so neither the PR's .gitignore nor a local file affects the result.
    with TemporaryDirectory() as tmp:
        subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
        (Path(tmp) / ".gitignore").write_text("".join(p + "\n" for p in patterns), encoding="utf-8", newline="\n")
        proc = subprocess.run(["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "--no-index", "--stdin"],
                              cwd=tmp, input="".join(p + "\n" for p in paths).encode("utf-8"), capture_output=True)
        if proc.returncode not in (0, 1):
            raise ValueError("无法核对审核路径")
        return set(proc.stdout.decode("utf-8").splitlines())


def inspect_rules(rules):
    covered = set()
    issues = []
    for rule in rules:
        if rule["type"] != "pull_request":
            continue
        params = rule["parameters"]
        if params.get("required_approving_review_count", 0) > 1:
            issues.append("存在全仓双审要求")
        for reviewer in params.get("required_reviewers", []):
            if reviewer["minimum_approvals"] < 2:
                continue
            matched = matches(reviewer["file_patterns"], ORDINARY | PROTECTED)
            covered.update(matched)
            for name in sorted(ORDINARY & matched):
                issues.append(f"规则 {rule['ruleset_id']} 重复要求双审 {name}")
    for name in sorted(PROTECTED - covered):
        issues.append(f"未匹配到专用双审规则 {name}")
    return issues


if __name__ == "__main__":
    problems = inspect_rules(json.load(sys.stdin))
    for problem in problems:
        print("::warning::" + problem)
    if problems:
        sys.exit(1)
    print(f"已核对 {len(SHARED)} 个共用文件、普通说明文件和关键双审路径。")
