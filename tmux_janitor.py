"""Read-only inspector for potentially idle tmux sessions."""

from __future__ import annotations

import argparse
import json
import math
import shlex
import subprocess
import sys
import time
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

__version__ = "0.2.0"

PLAIN_SHELLS = frozenset({"sh", "bash", "zsh", "fish", "dash", "ksh", "ash"})

FIELDS = (
    "session_id",
    "session_name",
    "session_created",
    "session_activity",
    "session_last_attached",
    "session_attached",
    "session_windows",
    "session_grouped",
    "window_panes",
    "pane_pid",
    "pane_current_command",
    "pane_in_mode",
    "pane_dead",
    "window_linked_sessions",
)


class TmuxJanitorError(RuntimeError):
    """Raised when tmux or ps inspection cannot be completed cleanly."""


def _to_int(value: str, default: int = 0) -> int:
    text = value.strip()
    if not text:
        return default
    try:
        return int(text)
    except ValueError:
        return default


def normalize_command(command: str) -> str:
    """Return the normalized executable basename, stripping login-shell '-' prefix."""
    text = command.strip()
    if not text:
        return ""
    return Path(text).name.lstrip("-")


def format_duration(seconds: int) -> str:
    """Format a duration in seconds into a compact human-readable string."""
    total = max(0, int(seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h" if hours else f"{days}d"
    if hours:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    if minutes:
        return f"{minutes}m"
    return f"{secs}s"


def parse_ps_children(ps_output: str) -> dict[str, list[str]]:
    """Parse `ps -axo ppid=,pid=` output into a mapping of parent PID -> child PIDs."""
    children: dict[str, list[str]] = defaultdict(list)
    for line in ps_output.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        parent, pid = parts[0], parts[1]
        if not (parent.isdigit() and pid.isdigit()):
            continue
        if parent == pid:
            continue
        children[parent].append(pid)
    return dict(children)


def _validate_hours(hours: float) -> float:
    if not math.isfinite(hours) or hours < 0:
        raise ValueError("空闲小时数必须是非负有限数字")
    return float(hours)


def evaluate_sessions(
    lines: str | Iterable[str],
    children: Mapping[str, Sequence[str]],
    hours: float,
    now: int | float | None = None,
) -> list[dict]:
    """Evaluate tmux `list-sessions -F` lines without invoking subprocesses."""
    threshold_hours = _validate_hours(hours)
    current_time = int(time.time()) if now is None else int(now)
    raw_lines = lines.splitlines() if isinstance(lines, str) else list(lines)

    results: list[dict] = []
    for line in raw_lines:
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != len(FIELDS):
            raise TmuxJanitorError(
                f"解析 tmux 输出失败：期望 {len(FIELDS)} 列，实际得到 {len(parts)} 列。"
            )
        row = dict(zip(FIELDS, parts, strict=True))
        last = max(
            _to_int(row[key])
            for key in ("session_created", "session_activity", "session_last_attached")
        )
        idle = max(0, current_time - last)
        pid = row["pane_pid"].strip()
        child_count = len(children.get(pid, ())) if pid else 0
        raw_cmd = row["pane_current_command"].strip()
        attached = _to_int(row["session_attached"])
        windows = _to_int(row["session_windows"])
        panes = _to_int(row["window_panes"])

        flags = {
            "仍有客户端": row["session_attached"].strip() != "0",
            "多个或共享窗口": row["session_windows"].strip() != "1"
            or row["session_grouped"].strip() != "0"
            or row["window_linked_sessions"].strip() != "1",
            "多个窗格": row["window_panes"].strip() != "1",
            "窗格不可用": row["pane_dead"].strip() != "0"
            or row["pane_in_mode"].strip() != "0",
            "前台不是普通 shell": normalize_command(raw_cmd) not in PLAIN_SHELLS,
            "存在子进程": child_count > 0,
            "未到空闲阈值": idle < threshold_hours * 3600,
        }
        reasons = [reason for reason, active in flags.items() if active]
        results.append(
            {
                "id": row["session_id"],
                "name": row["session_name"],
                "idle_seconds": idle,
                "idle_human": format_duration(idle),
                "windows": windows,
                "panes": panes,
                "attached": attached,
                "command": raw_cmd,
                "child_count": child_count,
                "review": not reasons,
                "keep": reasons,
            }
        )
    return results


def _tmux_base_cmd(
    socket: str | None = None,
    socket_path: str | None = None,
) -> list[str]:
    if socket and socket_path:
        raise ValueError("不能同时指定 --socket (-L) 和 --socket-path (-S)")
    cmd = ["tmux"]
    if socket:
        cmd.extend(["-L", socket])
    elif socket_path:
        cmd.extend(["-S", socket_path])
    return cmd


def build_kill_command(
    session_id: str,
    socket: str | None = None,
    socket_path: str | None = None,
) -> str:
    """Build a shell-quoted `tmux kill-session` command (never executed)."""
    parts = _tmux_base_cmd(socket=socket, socket_path=socket_path)
    parts.extend(["kill-session", "-t", session_id])
    return " ".join(shlex.quote(part) for part in parts)


def sort_sessions(rows: Sequence[dict], sort_by: str = "idle") -> list[dict]:
    """Return a sorted copy of session rows."""
    if sort_by == "name":
        return sorted(rows, key=lambda r: (r["name"].lower(), r["name"], r["id"]))
    if sort_by == "idle":
        return sorted(rows, key=lambda r: (-r["idle_seconds"], r["name"].lower(), r["id"]))
    raise ValueError(f"不支持的排序方式：{sort_by}")


def _is_no_server_error(stderr: str) -> bool:
    lowered = stderr.lower()
    return (
        "no server running" in lowered
        or "error connecting to" in lowered
        or "no such file or directory" in lowered
    )


def report(
    hours: float = 24,
    socket: str | None = None,
    socket_path: str | None = None,
) -> list[dict]:
    """Inspect running tmux sessions and return evaluated session dicts."""
    threshold_hours = _validate_hours(hours)
    cmd = _tmux_base_cmd(socket=socket, socket_path=socket_path)
    fmt = "\t".join("#{" + key + "}" for key in FIELDS)

    try:
        tmux_proc = subprocess.run(
            [*cmd, "list-sessions", "-F", fmt],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise TmuxJanitorError(
            "未找到 tmux 命令，请先安装 tmux 并确认它在 PATH 中。"
        ) from exc

    if tmux_proc.returncode != 0:
        detail = (tmux_proc.stderr or "").strip()
        if "no sessions" in detail.lower():
            return []
        if _is_no_server_error(detail):
            raise TmuxJanitorError(f"未发现运行中的 tmux 服务：{detail}")
        raise TmuxJanitorError(
            f"执行 tmux list-sessions 失败：{detail or f'退出码 {tmux_proc.returncode}'}"
        )

    if not tmux_proc.stdout.strip():
        return []

    try:
        ps_proc = subprocess.run(
            ["ps", "-axo", "ppid=,pid="],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise TmuxJanitorError(
            "未找到 ps 命令，无法检查窗格是否存在运行中的子进程。"
        ) from exc

    if ps_proc.returncode != 0:
        detail = (ps_proc.stderr or "").strip() or f"退出码 {ps_proc.returncode}"
        raise TmuxJanitorError(f"执行 ps 检查进程树失败：{detail}")

    children = parse_ps_children(ps_proc.stdout)
    return evaluate_sessions(tmux_proc.stdout, children, threshold_hours)


def _display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _pad_right(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def format_table(
    rows: Sequence[dict],
    *,
    total_count: int | None = None,
    review_count: int | None = None,
    keep_count: int | None = None,
    only_review: bool = False,
) -> str:
    """Format session rows into a readable aligned table with summary counts."""
    total = len(rows) if total_count is None else total_count
    review = sum(1 for r in rows if r["review"]) if review_count is None else review_count
    keep = (total - review) if keep_count is None else keep_count
    summary = f"共 {total} 个会话 · 建议人工检查 {review} · 保留 {keep}"

    if not rows:
        if total == 0:
            return f"未发现任何 tmux 会话。\n{summary}"
        if only_review:
            return f"没有符合条件的建议人工检查会话。\n{summary}"
        return summary

    headers = ("ID", "会话", "空闲", "前台命令", "判定")
    table_rows = [
        (
            r["id"],
            r["name"] or "-",
            r["idle_human"],
            r["command"] or "-",
            "建议人工检查" if r["review"] else "保留：" + "、".join(r["keep"]),
        )
        for r in rows
    ]

    widths = [
        max(_display_width(headers[i]), *( _display_width(row[i]) for row in table_rows ))
        for i in range(4)
    ]

    lines = [
        "  ".join(
            [_pad_right(headers[i], widths[i]) for i in range(4)] + [headers[4]]
        )
    ]
    for row in table_rows:
        lines.append(
            "  ".join([_pad_right(row[i], widths[i]) for i in range(4)] + [row[4]])
        )
    lines.append("")
    lines.append(summary)
    return "\n".join(lines)


def _parse_hours(value: str) -> float:
    try:
        hours = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"无效的小时数：{value!r}") from exc
    if not math.isfinite(hours) or hours < 0:
        raise argparse.ArgumentTypeError("空闲小时数必须是非负有限数字")
    return hours


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="只读盘点 tmux 会话，找出可能闲置的终端并说明其余会话保留原因（绝不自动结束会话）"
    )
    parser.add_argument(
        "--hours",
        type=_parse_hours,
        default=24.0,
        help="判定空闲的小时阈值，支持小数，例如 0.5 表示 30 分钟（默认：24）",
    )
    target_group = parser.add_mutually_exclusive_group()
    target_group.add_argument("--socket", help="tmux -L 使用的服务名称")
    target_group.add_argument("--socket-path", help="tmux -S 使用的 socket 文件路径")
    parser.add_argument(
        "--only-review",
        action="store_true",
        help="仅显示建议人工检查的候选会话",
    )
    parser.add_argument(
        "--sort",
        choices=("idle", "name"),
        default="idle",
        help="排序方式：idle 按空闲时长降序（默认），name 按会话名升序",
    )
    parser.add_argument(
        "--suggest-commands",
        action="store_true",
        help="为建议人工检查的会话打印可复制的 tmux kill-session 命令（仅打印，绝不执行）",
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def main(argv: Sequence[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        all_rows = report(
            hours=args.hours,
            socket=args.socket,
            socket_path=args.socket_path,
        )
    except (TmuxJanitorError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    sorted_rows = sort_sessions(all_rows, sort_by=args.sort)
    total_count = len(sorted_rows)
    review_count = sum(1 for row in sorted_rows if row["review"])
    keep_count = total_count - review_count
    display_rows = (
        [row for row in sorted_rows if row["review"]]
        if args.only_review
        else sorted_rows
    )

    if args.json:
        output_rows = display_rows
        if args.suggest_commands:
            output_rows = [
                {
                    **row,
                    "suggested_command": (
                        build_kill_command(
                            row["id"],
                            socket=args.socket,
                            socket_path=args.socket_path,
                        )
                        if row["review"]
                        else None
                    ),
                }
                for row in display_rows
            ]
        print(json.dumps(output_rows, ensure_ascii=False, indent=2))
        return 0

    print(
        format_table(
            display_rows,
            total_count=total_count,
            review_count=review_count,
            keep_count=keep_count,
            only_review=args.only_review,
        )
    )

    if args.suggest_commands:
        review_rows = [row for row in display_rows if row["review"]]
        print()
        if review_rows:
            print("建议人工确认后执行的清理命令（本工具不会自动执行）：")
            for row in review_rows:
                print(
                    build_kill_command(
                        row["id"],
                        socket=args.socket,
                        socket_path=args.socket_path,
                    )
                )
        else:
            print("无建议清理命令（没有符合条件的建议人工检查会话）。")

    return 0


if __name__ == "__main__":
    sys.exit(main())
