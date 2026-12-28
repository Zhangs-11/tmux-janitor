# tmux-janitor

[简体中文](README.md) | [English](README.en.md)

[![CI](https://github.com/Zhangs-11/tmux-janitor/actions/workflows/ci.yml/badge.svg)](https://github.com/Zhangs-11/tmux-janitor/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**Which tmux sessions are actually idle?**

A strictly read-only, zero-dependency Python CLI that audits running `tmux` sessions, surfaces likely idle plain-shell candidates for human review, and explains why every active session should be kept.

---

## Motivation

Long-running dev servers quickly accumulate dozens of `tmux` sessions—some running builds, training jobs, SSH tunnels, editors, or coding agents, while others are abandoned login shells (`-zsh` / `-bash`) from days ago. Blindly batch-killing sessions risks destroying active work, while manually attaching to each session is tedious. `tmux-janitor` gives you a conservative, read-only health check at a glance.

---

## Safety Guarantees

- **Strictly Read-Only**: Only runs `tmux list-sessions -F ...` and `ps -axo ppid=,pid=`. **Never** runs `kill-session`, `detach-client`, `send-keys`, or `capture-pane`, and never inspects terminal screen contents.
- **Conservative Keep Rules**: A session is marked for human review (`review: true`) only when **all** of the following hold:
  1. Zero attached clients (`attached == 0`)
  2. Single window and not a grouped/linked session (`windows == 1`)
  3. Single pane (`panes == 1`)
  4. Active normal pane (not dead, not in copy-mode)
  5. Foreground command is a plain shell (`sh`, `bash`, `zsh`, `fish`, `dash`, `ksh`, `ash`, including login-shell prefixes like `-zsh` / `-bash`)
  6. Zero child processes detected under the pane PID (`child_count == 0`)
  7. Idle duration meets the configured threshold (default 24 hours, computed from `max(session_created, session_activity, session_last_attached)`)
- **Suggest-Only Cleanup Commands**: Even with `--suggest-commands`, it only prints `shlex.quote`-escaped `tmux kill-session -t ...` commands for manual copy-paste after human confirmation.
- **Zero Third-Party Dependencies**: Python 3.11+ standard library plus system `tmux` and `ps`.

---

## Installation

Requires Python 3.11+, macOS or Linux, and `tmux` + `ps`.

```sh
# Option 1: pipx (recommended)
pipx install git+https://github.com/Zhangs-11/tmux-janitor.git

# Option 2: uv tool
uv tool install git+https://github.com/Zhangs-11/tmux-janitor.git

# Option 3: pip
pip install git+https://github.com/Zhangs-11/tmux-janitor.git

# Option 4: Run directly without installing
git clone https://github.com/Zhangs-11/tmux-janitor.git
cd tmux-janitor
python3 tmux_janitor.py --help
```

---

## Usage Examples

```sh
# Audit with default 24h idle threshold, sorted longest-idle first
tmux-janitor

# Show only candidates idle >= 30 minutes
tmux-janitor --hours 0.5 --only-review

# Audit a named tmux socket (-L) and print copy-pasteable kill commands
tmux-janitor --socket work --suggest-commands

# Audit a custom socket path (-S), sort by session name, emit JSON
tmux-janitor --socket-path /tmp/tmux-custom.sock --sort name --json
```

---

## CLI Options

| Flag | Description |
| --- | --- |
| `--hours FLOAT` | Idle threshold in hours (supports decimals like `0.5`, default `24`; rejects negative/`NaN`/`inf`) |
| `--socket NAME` | Target `tmux -L NAME` server (mutually exclusive with `--socket-path`) |
| `--socket-path PATH` | Target `tmux -S PATH` socket file (mutually exclusive with `--socket`) |
| `--only-review` | Output only sessions marked `review: true` |
| `--sort {idle,name}` | Sort by descending idle duration (`idle`, default) or ascending session name (`name`) |
| `--suggest-commands` | Print `shlex.quote`-escaped `tmux kill-session` suggestions without executing; adds `suggested_command` in `--json` mode |
| `--json` | Output structured JSON array |
| `--version` | Show CLI version (`0.2.0`) |

---

## JSON Schema

| Field | Type | Description |
| --- | --- | --- |
| `id` | `string` | tmux session ID (e.g., `"$0"`) |
| `name` | `string` | tmux session name (`session_name`) |
| `idle_seconds` | `int` | Estimated idle duration in seconds (clamped non-negative on clock skew) |
| `idle_human` | `string` | Human-readable idle duration (e.g., `"2d 3h"`, `"45m"`, `"12s"`) |
| `windows` | `int` | Window count in the session |
| `panes` | `int` | Pane count in the active window |
| `attached` | `int` | Number of attached clients |
| `command` | `string` | Foreground command (`pane_current_command`, e.g. `"-zsh"`, `"python3"`) |
| `child_count` | `int` | Direct child processes of the pane PID observed via `ps` |
| `review` | `bool` | `true` if no keep rule triggered |
| `keep` | `string[]` | Reasons the session should be kept (empty when `review` is `true`) |
| `suggested_command` | `string \| null` | Present only when `--json --suggest-commands` are both passed |

---

## Honest Limitations

- **Two-Snapshot Consistency**: `tmux list-sessions` and `ps` are sampled separately, so short-lived child processes can start or exit between the two calls.
- **No Screen or Input Buffer Inspection**: Never inspects half-typed commands, shell history, or scrollback buffers.
- **Daemonized / Reparented Processes**: Detached daemons reparented to PID 1 cannot be attributed back to a pane via `ppid`.
- **Multi-Window Conservatism**: Because `tmux list-sessions` exposes active-window pane metadata only, multi-window, grouped/linked, or multi-pane sessions are always conservatively kept.
- **Platform**: Targets macOS and Linux with POSIX `ps -axo ppid=,pid=` and `tmux`; pure unit tests for `evaluate_sessions()` also run on Windows.

---

## Local Development & Testing

```sh
python3 -m unittest discover -v
```

Includes both pure unit tests and isolated tmux integration tests (`tmux -L check-<uuid> -f /dev/null`) that never touch your active tmux server.

---

## License

[MIT](LICENSE) © 2026 Zhangs-11
