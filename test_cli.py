import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import tmux_janitor as tool


def make_tmux_line(
    *,
    session_id="$0",
    session_name="work",
    session_created=1_700_000_000,
    session_activity=1_700_000_000,
    session_last_attached="",
    session_attached=0,
    session_windows=1,
    session_grouped=0,
    window_panes=1,
    pane_pid=1000,
    pane_current_command="zsh",
    pane_in_mode=0,
    pane_dead=0,
    window_linked_sessions=1,
):
    values = [
        session_id,
        session_name,
        str(session_created),
        str(session_activity),
        "" if session_last_attached == "" else str(session_last_attached),
        str(session_attached),
        str(session_windows),
        str(session_grouped),
        str(window_panes),
        str(pane_pid),
        pane_current_command,
        str(pane_in_mode),
        str(pane_dead),
        str(window_linked_sessions),
    ]
    return "\t".join(values)


class UnitTests(unittest.TestCase):
    NOW = 1_700_100_000  # 100,000s (~27h 46m) after default 1_700_000_000

    def test_login_shells_recognized_as_plain_shell(self):
        shells = ["-zsh", "-bash", "-sh", "-fish", "/bin/zsh", "dash", "ksh", "ash"]
        lines = [
            make_tmux_line(
                session_id=f"${idx}",
                session_name=f"shell-{idx}",
                pane_pid=2000 + idx,
                pane_current_command=cmd,
            )
            for idx, cmd in enumerate(shells)
        ]
        rows = tool.evaluate_sessions(lines, {}, hours=24, now=self.NOW)
        self.assertEqual(len(rows), len(shells))
        for cmd, row in zip(shells, rows, strict=True):
            self.assertTrue(row["review"], f"Expected {cmd!r} to be review=True: {row}")
            self.assertEqual(row["keep"], [])
            self.assertEqual(row["command"], cmd)

    def test_plain_idle_shell_schema(self):
        line = make_tmux_line(
            session_id="$3",
            session_name="old-shell",
            session_created=self.NOW - 183600,  # 2d 3h
            session_activity=self.NOW - 183600,
            pane_current_command="-zsh",
        )
        rows = tool.evaluate_sessions(line, {}, hours=24, now=self.NOW)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(
            row,
            {
                "id": "$3",
                "name": "old-shell",
                "idle_seconds": 183600,
                "idle_human": "2d 3h",
                "windows": 1,
                "panes": 1,
                "attached": 0,
                "command": "-zsh",
                "child_count": 0,
                "review": True,
                "keep": [],
            },
        )

    def test_active_foreground_commands_kept(self):
        for cmd in ("python3", "claude", "vim", "ssh", ""):
            line = make_tmux_line(pane_current_command=cmd)
            row = tool.evaluate_sessions(line, {}, hours=24, now=self.NOW)[0]
            self.assertFalse(row["review"])
            self.assertIn("前台不是普通 shell", row["keep"])

    def test_child_process_kept_and_ps_parsing_safe(self):
        ps_out = "\n".join(
            [
                "PPID PID",
                "  1000   1001",
                "  1000   1002  extra-col",
                "  1000   1000",  # self-parenting ignored
                "malformed",
                "abc def",
                "   500    501",
            ]
        )
        children = tool.parse_ps_children(ps_out)
        self.assertEqual(children, {"1000": ["1001", "1002"], "500": ["501"]})

        line = make_tmux_line(pane_pid=1000, pane_current_command="-bash")
        row = tool.evaluate_sessions(line, children, hours=24, now=self.NOW)[0]
        self.assertFalse(row["review"])
        self.assertEqual(row["child_count"], 2)
        self.assertIn("存在子进程", row["keep"])

    def test_attached_client_kept(self):
        line = make_tmux_line(session_attached=1, pane_current_command="zsh")
        row = tool.evaluate_sessions(line, {}, hours=24, now=self.NOW)[0]
        self.assertFalse(row["review"])
        self.assertEqual(row["attached"], 1)
        self.assertIn("仍有客户端", row["keep"])

    def test_multiple_windows_grouped_and_linked_kept(self):
        cases = [
            {"session_windows": 2},
            {"session_grouped": 1},
            {"window_linked_sessions": 2},
        ]
        for overrides in cases:
            line = make_tmux_line(**overrides)
            row = tool.evaluate_sessions(line, {}, hours=24, now=self.NOW)[0]
            self.assertFalse(row["review"])
            self.assertIn("多个或共享窗口", row["keep"])

    def test_multiple_panes_kept(self):
        line = make_tmux_line(window_panes=3)
        row = tool.evaluate_sessions(line, {}, hours=24, now=self.NOW)[0]
        self.assertFalse(row["review"])
        self.assertEqual(row["panes"], 3)
        self.assertIn("多个窗格", row["keep"])

    def test_dead_and_copy_mode_panes_kept(self):
        for overrides in ({"pane_dead": 1}, {"pane_in_mode": 1}):
            line = make_tmux_line(**overrides)
            row = tool.evaluate_sessions(line, {}, hours=24, now=self.NOW)[0]
            self.assertFalse(row["review"])
            self.assertIn("窗格不可用", row["keep"])

    def test_float_hours_threshold_boundary(self):
        below = make_tmux_line(
            session_id="$1",
            session_created=self.NOW - 1799,
            session_activity=self.NOW - 1799,
        )
        at_threshold = make_tmux_line(
            session_id="$2",
            session_created=self.NOW - 1800,
            session_activity=self.NOW - 1800,
        )
        rows = tool.evaluate_sessions([below, at_threshold], {}, hours=0.5, now=self.NOW)
        self.assertFalse(rows[0]["review"])
        self.assertIn("未到空闲阈值", rows[0]["keep"])
        self.assertTrue(rows[1]["review"])
        self.assertEqual(rows[1]["keep"], [])

    def test_negative_clock_skew_clamped(self):
        future = make_tmux_line(
            session_created=self.NOW + 600,
            session_activity=self.NOW + 600,
        )
        row = tool.evaluate_sessions(future, {}, hours=0, now=self.NOW)[0]
        self.assertEqual(row["idle_seconds"], 0)
        self.assertEqual(row["idle_human"], "0s")
        self.assertTrue(row["review"])

    def test_format_duration(self):
        self.assertEqual(tool.format_duration(-10), "0s")
        self.assertEqual(tool.format_duration(0), "0s")
        self.assertEqual(tool.format_duration(12), "12s")
        self.assertEqual(tool.format_duration(59), "59s")
        self.assertEqual(tool.format_duration(60), "1m")
        self.assertEqual(tool.format_duration(45 * 60 + 20), "45m")
        self.assertEqual(tool.format_duration(3600), "1h")
        self.assertEqual(tool.format_duration(3600 + 5 * 60), "1h 5m")
        self.assertEqual(tool.format_duration(86400 * 2), "2d")
        self.assertEqual(tool.format_duration(86400 * 2 + 3 * 3600), "2d 3h")

    def test_build_kill_command_quoting_and_socket_options(self):
        self.assertEqual(
            tool.build_kill_command("$0"),
            "tmux kill-session -t '$0'",
        )
        self.assertEqual(
            tool.build_kill_command("$1", socket="work"),
            "tmux -L work kill-session -t '$1'",
        )
        self.assertEqual(
            tool.build_kill_command("$2", socket="my sock;bad"),
            "tmux -L 'my sock;bad' kill-session -t '$2'",
        )
        self.assertEqual(
            tool.build_kill_command("$3", socket_path="/tmp/tmux dir/sock"),
            "tmux -S '/tmp/tmux dir/sock' kill-session -t '$3'",
        )

    def test_cli_sort_only_review_json_and_suggest_commands(self):
        sample_rows = [
            {
                "id": "$2",
                "name": "zeta-idle",
                "idle_seconds": 90000,
                "idle_human": "1d 1h",
                "windows": 1,
                "panes": 1,
                "attached": 0,
                "command": "-zsh",
                "child_count": 0,
                "review": True,
                "keep": [],
            },
            {
                "id": "$1",
                "name": "alpha-active",
                "idle_seconds": 120,
                "idle_human": "2m",
                "windows": 1,
                "panes": 1,
                "attached": 0,
                "command": "python3",
                "child_count": 1,
                "review": False,
                "keep": ["前台不是普通 shell", "存在子进程", "未到空闲阈值"],
            },
            {
                "id": "$0",
                "name": "beta-idle",
                "idle_seconds": 200000,
                "idle_human": "2d 7h",
                "windows": 1,
                "panes": 1,
                "attached": 0,
                "command": "bash",
                "child_count": 0,
                "review": True,
                "keep": [],
            },
        ]

        with mock.patch.object(tool, "report", return_value=sample_rows):
            # Default sort=idle (stalest first) + json
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = tool.main(["--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual([r["name"] for r in data], ["beta-idle", "zeta-idle", "alpha-active"])

            # Sort by name + only-review + json
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = tool.main(["--sort", "name", "--only-review", "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual([r["name"] for r in data], ["beta-idle", "zeta-idle"])

            # Human output + suggest-commands with --socket
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = tool.main(["--socket", "dev team", "--suggest-commands"])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("共 3 个会话 · 建议人工检查 2 · 保留 1", out)
            self.assertIn("tmux -L 'dev team' kill-session -t '$0'", out)
            self.assertIn("tmux -L 'dev team' kill-session -t '$2'", out)
            self.assertNotIn("kill-session -t '$1'", out)

            # Human output + only-review
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = tool.main(["--only-review"])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertNotIn("alpha-active", out)
            self.assertIn("beta-idle", out)
            self.assertIn("共 3 个会话 · 建议人工检查 2 · 保留 1", out)

    def test_cli_validation_and_version(self):
        proc = subprocess.run(
            [sys.executable, tool.__file__, "--version"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn(tool.__version__, proc.stdout)

        for bad_hours in ("-1", "nan", "inf", "-inf"):
            err = io.StringIO()
            with redirect_stderr(err):
                with self.assertRaises(SystemExit) as ctx:
                    tool.main(["--hours", bad_hours])
            self.assertEqual(ctx.exception.code, 2)

        err = io.StringIO()
        with redirect_stderr(err):
            with self.assertRaises(SystemExit) as ctx:
                tool.main(["--socket", "a", "--socket-path", "/tmp/a"])
        self.assertEqual(ctx.exception.code, 2)

    def test_clean_errors_for_missing_binaries_and_empty_sessions(self):
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError("tmux")):
            err = io.StringIO()
            with redirect_stderr(err):
                rc = tool.main([])
            self.assertEqual(rc, 1)
            self.assertIn("未找到 tmux", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())

        tmux_ok = subprocess.CompletedProcess(
            args=["tmux"],
            returncode=0,
            stdout=make_tmux_line() + "\n",
            stderr="",
        )
        with mock.patch.object(
            subprocess, "run", side_effect=[tmux_ok, FileNotFoundError("ps")]
        ):
            err = io.StringIO()
            with redirect_stderr(err):
                rc = tool.main([])
            self.assertEqual(rc, 1)
            self.assertIn("未找到 ps", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())

        empty_ok = subprocess.CompletedProcess(
            args=["tmux"], returncode=0, stdout="", stderr=""
        )
        with mock.patch.object(subprocess, "run", return_value=empty_ok):
            out = io.StringIO()
            with redirect_stdout(out):
                rc = tool.main([])
            self.assertEqual(rc, 0)
            self.assertIn("共 0 个会话 · 建议人工检查 0 · 保留 0", out.getvalue())


class IsolatedTmuxIntegrationTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which("tmux"):
            self.skipTest("需要 tmux")

    def test_help_cli(self):
        out = subprocess.check_output([sys.executable, tool.__file__, "--help"], text=True)
        self.assertIn("--only-review", out)
        self.assertIn("--suggest-commands", out)
        self.assertIn("--socket-path", out)

    @staticmethod
    def _wait_for_commands(tmux_cmd: list[str], expected: dict[str, str], timeout: float = 3.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            proc = subprocess.run(
                [*tmux_cmd, "list-sessions", "-F", "#{session_name}\t#{pane_current_command}"],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                current = {}
                for line in proc.stdout.splitlines():
                    if "\t" in line:
                        name, cmd = line.split("\t", 1)
                        current[name] = Path(cmd).name.lstrip("-")
                if all(current.get(name) == want for name, want in expected.items()):
                    return
            time.sleep(0.05)

    def test_isolated_server_active_and_idle_sessions(self):
        socket_name = "check-" + uuid.uuid4().hex[:12]
        tmux_cmd = ["tmux", "-L", socket_name]
        subprocess.run(
            [*tmux_cmd, "-f", "/dev/null", "new-session", "-d", "-s", "active-job", "sleep", "30"],
            check=True,
        )
        try:
            subprocess.run(
                [*tmux_cmd, "new-session", "-d", "-s", "idle-shell", "sh"],
                check=True,
            )
            self._wait_for_commands(tmux_cmd, {"active-job": "sleep", "idle-shell": "sh"})
            rows = tool.report(hours=0, socket=socket_name)
            by_name = {row["name"]: row for row in rows}
            self.assertEqual(set(by_name.keys()), {"active-job", "idle-shell"})

            active = by_name["active-job"]
            self.assertFalse(active["review"])
            self.assertIn("前台不是普通 shell", active["keep"])
            self.assertEqual(active["command"], "sleep")

            idle = by_name["idle-shell"]
            self.assertTrue(idle["review"])
            self.assertEqual(idle["keep"], [])
            self.assertEqual(idle["windows"], 1)
            self.assertEqual(idle["panes"], 1)
            self.assertEqual(idle["attached"], 0)
            self.assertEqual(idle["child_count"], 0)

            # Verify CLI end-to-end with --only-review and --suggest-commands
            proc = subprocess.run(
                [
                    sys.executable,
                    tool.__file__,
                    "--hours",
                    "0",
                    "--socket",
                    socket_name,
                    "--only-review",
                    "--suggest-commands",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("idle-shell", proc.stdout)
            self.assertNotIn("active-job", proc.stdout)
            self.assertIn("共 2 个会话 · 建议人工检查 1 · 保留 1", proc.stdout)
            self.assertIn(
                f"tmux -L {socket_name} kill-session -t '{idle['id']}'",
                proc.stdout,
            )

            # Strictly read-only: verify BOTH sessions are still alive afterward
            subprocess.run([*tmux_cmd, "has-session", "-t", "=active-job"], check=True)
            subprocess.run([*tmux_cmd, "has-session", "-t", "=idle-shell"], check=True)
        finally:
            subprocess.run(
                [*tmux_cmd, "kill-server"],
                capture_output=True,
                check=False,
            )
            tmp_base = Path(os.environ.get("TMUX_TMPDIR") or "/tmp")
            (tmp_base / f"tmux-{os.getuid()}" / socket_name).unlink(missing_ok=True)

    def test_isolated_socket_path_option(self):
        with tempfile.TemporaryDirectory(prefix="tmux-janitor-check-") as tmpdir:
            sock_path = str(Path(tmpdir) / "test.sock")
            tmux_cmd = ["tmux", "-S", sock_path]
            subprocess.run(
                [*tmux_cmd, "-f", "/dev/null", "new-session", "-d", "-s", "sock-shell", "sh"],
                check=True,
            )
            try:
                self._wait_for_commands(tmux_cmd, {"sock-shell": "sh"})
                proc = subprocess.run(
                    [
                        sys.executable,
                        tool.__file__,
                        "--hours",
                        "0",
                        "--socket-path",
                        sock_path,
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                rows = json.loads(proc.stdout)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["name"], "sock-shell")
                self.assertTrue(rows[0]["review"])
                subprocess.run([*tmux_cmd, "has-session", "-t", "=sock-shell"], check=True)
            finally:
                subprocess.run(
                    [*tmux_cmd, "kill-server"],
                    capture_output=True,
                    check=False,
                )

    def test_no_running_server_clean_error(self):
        missing_socket = "check-missing-" + uuid.uuid4().hex[:12]
        proc = subprocess.run(
            [sys.executable, tool.__file__, "--socket", missing_socket],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertIn("未发现运行中的 tmux 服务", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
