"""Status tracker - Show job application statistics and dashboard."""

from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.panel import Panel
from rich.columns import Columns

from bosshunter.db import (
    get_db, get_stats, get_funnel_stats,
    get_daily_activity, get_top_companies, get_recent_history
)

console = Console()

STATUS_LABELS = {
    "pending": "待评分",
    "scored": "已评分",
    "filtered": "已过滤",
    "ready": "待确认",
    "approved": "已确认",
    "skipped": "已跳过",
    "sent": "已发送",
    "replied": "已回复",
    "resume_sent": "简历已发",
    "needs_resume": "待手动发简历",
    "follow_up_sent": "已跟进",
    "rejected": "已拒绝",
    "error": "发送失败",
}

STATUS_STYLES = {
    "pending": "dim",
    "scored": "yellow",
    "filtered": "dim red",
    "ready": "cyan",
    "approved": "blue",
    "skipped": "dim",
    "sent": "green",
    "replied": "bold green",
    "resume_sent": "bold cyan",
    "needs_resume": "bold yellow",
    "follow_up_sent": "cyan",
    "rejected": "dim red",
    "error": "red",
}

# Statuses are mutually exclusive current states: a job that got a reply
# leaves "sent" for "replied"/"resume_sent"/..., so the reply-rate
# denominator must count every job that was ever sent, mirroring the
# funnel buckets in db.get_funnel_stats （发送 / 回复）.
_SENT_STATUSES = ("sent", "replied", "resume_sent", "needs_resume", "follow_up_sent")
_REPLIED_STATUSES = ("replied", "resume_sent", "needs_resume")


def _reply_rate_counts(stats: dict) -> tuple[int, int]:
    """Return (replied, sent) counts for the reply rate."""
    replied = sum(stats.get(status, 0) for status in _REPLIED_STATUSES)
    sent = sum(stats.get(status, 0) for status in _SENT_STATUSES)
    return replied, sent


def show_status() -> None:
    """Display job application status summary (simple view)."""
    db = get_db()
    stats = get_stats(db)

    if not stats:
        console.print("[yellow]暂无数据[/yellow]")
        db.close()
        return

    total = sum(stats.values())

    table = Table(title="投递状态统计", show_header=True, header_style="bold")
    table.add_column("状态", width=12)
    table.add_column("数量", width=8, justify="right")
    table.add_column("占比", width=8, justify="right")

    for status, count in sorted(stats.items(), key=lambda x: list(STATUS_LABELS.keys()).index(x[0]) if x[0] in STATUS_LABELS else 99):
        label = STATUS_LABELS.get(status, status)
        style = STATUS_STYLES.get(status, "")
        pct = f"{count/total*100:.0f}%" if total > 0 else "0%"
        # Unknown statuses have no style; "[]label[/]" is invalid Rich markup,
        # and a raw status/company string may itself contain "[/]"-like text.
        styled_label = f"[{style}]{escape(label)}[/{style}]" if style else escape(label)
        table.add_row(styled_label, str(count), pct)

    table.add_row("[bold]总计[/bold]", f"[bold]{total}[/bold]", "100%")

    console.print(table)

    # Funnel display
    replied, sent = _reply_rate_counts(stats)
    if sent > 0:
        reply_rate = replied / sent * 100
        console.print(f"\n[bold]回复率: {reply_rate:.1f}%[/bold] ({replied}/{sent})")

    db.close()


def show_dashboard() -> None:
    """Display full terminal dashboard with funnel, trends, and activity."""
    db = get_db()
    stats = get_stats(db)

    if not stats:
        console.print("[yellow]暂无数据，请先运行 bosshunter run[/yellow]")
        db.close()
        return

    # === Section 1: Funnel ===
    funnel = get_funnel_stats(db)
    funnel_panel = _build_funnel_panel(funnel)

    # === Section 2: Status Table ===
    status_panel = _build_status_panel(stats)

    # Print header
    console.print(Panel("[bold cyan]BossHunter Dashboard[/bold cyan]", style="cyan"))
    console.print()

    # Funnel + Status side by side
    console.print(Columns([funnel_panel, status_panel], equal=True, expand=True))
    console.print()

    # === Section 3: Daily Activity ===
    daily = get_daily_activity(db, days=7)
    if daily:
        daily_panel = _build_daily_panel(daily)
        console.print(daily_panel)
        console.print()

    # === Section 4: Top Companies ===
    companies = get_top_companies(db, limit=5)
    if companies:
        company_panel = _build_company_panel(companies)
        console.print(company_panel)
        console.print()

    # === Section 5: Recent Activity ===
    history = get_recent_history(db, limit=10)
    if history:
        history_panel = _build_history_panel(history)
        console.print(history_panel)

    db.close()


def _build_funnel_panel(funnel: dict) -> Panel:
    """Build funnel visualization panel."""
    max_val = max(funnel.values()) if funnel.values() else 1
    bar_width = 28

    lines = []
    for label, count in funnel.items():
        bar_len = int(count / max_val * bar_width) if max_val > 0 else 0
        bar = "█" * bar_len
        lines.append(f"{escape(str(label)):　<4} {bar} {count}")

    text = "\n".join(lines)
    return Panel(text, title="[bold]转化漏斗[/bold]", border_style="green")


def _build_status_panel(stats: dict) -> Panel:
    """Build status summary panel."""
    total = sum(stats.values())
    lines = []
    for status in STATUS_LABELS:
        if status in stats:
            count = stats[status]
            label = STATUS_LABELS[status]
            pct = f"{count/total*100:.0f}%" if total > 0 else "0%"
            lines.append(f"{label}: {count} ({pct})")

    replied, sent = _reply_rate_counts(stats)
    if sent > 0:
        lines.append(f"\n回复率: {replied/sent*100:.1f}%")

    text = "\n".join(lines)
    return Panel(text, title="[bold]状态统计[/bold]", border_style="blue")


def _build_daily_panel(daily: list[dict]) -> Panel:
    """Build 7-day activity trend panel."""
    # Aggregate by day
    day_counts: dict[str, dict[str, int]] = {}
    for row in daily:
        day = row["day"]
        action = row["action"]
        cnt = row["cnt"]
        if day not in day_counts:
            day_counts[day] = {}
        day_counts[day][action] = cnt

    lines = []
    for day in sorted(day_counts.keys(), reverse=True)[:7]:
        actions = day_counts[day]
        sent = actions.get("sent", 0)
        total_actions = sum(actions.values())
        bar = "■" * min(total_actions, 20)
        lines.append(f"{day[5:]} {bar} ({total_actions}条, 发送{sent})")

    text = "\n".join(lines) if lines else "暂无近期活动"
    return Panel(text, title="[bold]7日趋势[/bold]", border_style="yellow")


def _build_company_panel(companies: list[dict]) -> Panel:
    """Build top companies panel."""
    lines = []
    for i, row in enumerate(companies, 1):
        company = escape(str(row["company"] or "")[:12])
        avg = int(row["avg_score"])
        count = row["job_count"]
        lines.append(f"{i}. {company:　<8} 均分{avg} ({count}个岗位)")

    text = "\n".join(lines)
    return Panel(text, title="[bold]Top 公司[/bold]", border_style="magenta")


# Every action the backend writes to history (db.py, greeter.py, scorer.py,
# monitor.py, sender.py, ui/confirm.py, web/server.py). The panel used to
# carry only five entries, so frequent actions like replied/needs_resume
# leaked their raw English codes into `bosshunter status` output.
HISTORY_ACTION_LABELS: dict[str, str] = {
    "sent": "[green]发送[/green]",
    "manual_sent": "[green]手动已发送[/green]",
    "approved": "[blue]确认[/blue]",
    "error": "[red]失败[/red]",
    "skipped": "[dim]跳过[/dim]",
    "replied": "[bold green]回复[/bold green]",
    "auto_replied": "[green]自动回复[/green]",
    "hr_reply_detected": "[yellow]HR 有新消息[/yellow]",
    "reply_pending": "[yellow]待确认回复[/yellow]",
    "reply_dismissed": "[dim]已放弃回复[/dim]",
    "needs_resume": "[bold yellow]待手动发简历[/bold yellow]",
    "resume_sent": "[bold cyan]简历已发[/bold cyan]",
    "resume_failed": "[red]简历生成失败[/red]",
    "resume_failed_dismissed": "[dim]已放弃简历失败[/dim]",
    "follow_up_sent": "[cyan]已跟进[/cyan]",
    "rejected": "[dim red]拒绝[/dim red]",
    "status_changed": "[blue]手动修改状态[/blue]",
    "greeting_selected": "[blue]已选招呼语[/blue]",
    "greeting_edited": "[blue]已编辑招呼语[/blue]",
    "greeting_failed": "[red]招呼语生成失败[/red]",
    "score_failed": "[red]评分失败[/red]",
    "agent_evaluated": "[dim]Agent 评估[/dim]",
    "scrape": "[dim]采集[/dim]",
    "scored": "[yellow]评分[/yellow]",
    "filtered": "[dim]过滤[/dim]",
    "ready": "[cyan]待确认[/cyan]",
    "soft_deleted": "[dim]移入回收站[/dim]",
    "restored": "[dim]已恢复[/dim]",
    "outreach_resume_edited": "[cyan]已保存图片简历[/cyan]",
    "outreach_resume_reviewed": "[cyan]已确认图片简历[/cyan]",
}


def _build_history_panel(history: list[dict]) -> Panel:
    """Build recent activity panel."""
    lines = []
    for row in history:
        ts = row["created_at"][11:16] if row["created_at"] and len(row["created_at"]) > 16 else "??:??"
        action = HISTORY_ACTION_LABELS.get(row["action"], escape(str(row["action"] or "")))
        company = escape((row["company"] or "")[:8])
        title = escape((row["title"] or "")[:12])
        lines.append(f"[dim]{ts}[/dim] {action} → {company} {title}")

    text = "\n".join(lines)
    return Panel(text, title="[bold]近期动态[/bold]", border_style="cyan")
