import argparse
import json
import subprocess
import time
from collections import defaultdict
from pathlib import Path

FIELDS = [
    "session_id",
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
]


def report(hours, socket=None):
    cmd = ["tmux"]
    if socket:
        cmd += ["-L", socket]
    fmt = "\t".join("#{" + key + "}" for key in FIELDS)
    lines = subprocess.check_output([*cmd, "list-sessions", "-F", fmt], text=True)
    children = defaultdict(list)
    for line in subprocess.check_output(
        ["ps", "-axo", "ppid=,pid="], text=True
    ).splitlines():
        parent, pid = line.split()
        children[parent].append(pid)
    for line in lines.splitlines():
        row = dict(zip(FIELDS, line.split("\t"), strict=True))
        last = max(
            int(row[k] or 0)
            for k in ("session_created", "session_activity", "session_last_attached")
        )
        idle = int(time.time()) - last
        pid = row["pane_pid"]
        flags = {
            "仍有客户端": row["session_attached"] != "0",
            "多个或共享窗口": row["session_windows"] != "1"
            or row["session_grouped"] != "0"
            or row["window_linked_sessions"] != "1",
            "多个窗格": row["window_panes"] != "1",
            "窗格不可用": row["pane_dead"] != "0" or row["pane_in_mode"] != "0",
            "前台不是普通 shell": Path(row["pane_current_command"]).name
            not in {"sh", "bash", "zsh", "fish", "dash"},
            "存在子进程": bool(children.get(pid)),
            "未到空闲阈值": idle < hours * 3600,
        }
        reasons = [k for k, v in flags.items() if v]
        yield {
            "id": row["session_id"],
            "idle_seconds": idle,
            "review": not reasons,
            "keep": reasons,
        }


def main():
    parser = argparse.ArgumentParser(description="只读盘点 tmux 会话")
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--socket", help="tmux -L 使用的服务名称")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.hours < 0:
        parser.error("空闲小时不能为负")
    result = list(report(args.hours, args.socket))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for row in result:
            print(
                row["id"],
                row["idle_seconds"],
                "秒",
                "建议人工检查" if row["review"] else "保留：" + "、".join(row["keep"]),
            )


if __name__ == "__main__":
    main()
