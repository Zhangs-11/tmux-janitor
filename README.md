# tmux-janitor

[简体中文](README.md) | [English](README.en.md)

[![CI](https://github.com/Zhangs-11/tmux-janitor/actions/workflows/ci.yml/badge.svg)](https://github.com/Zhangs-11/tmux-janitor/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**Which tmux sessions are actually idle?**

当服务器上同时挂着多个远程开发会话、长跑任务或 AI Agent 终端时，`tmux-janitor` 以**严格只读**的方式盘点所有 tmux 会话：挑出可能闲置的纯 shell 候选供人工复核，并逐条解释其余会话为什么应当保留。

A strictly read-only, zero-dependency Python CLI that audits running `tmux` sessions, surfaces likely idle plain-shell sessions for human review, and explains why active sessions should be kept.

---

## 为什么做这个工具 / Motivation

在日常远程开发或长期运行的开发机上，`tmux ls` 常常很快堆满十几个甚至几十个会话：
- 有的正在跑构建、训练、SSH 隧道、编辑器或编码 Agent；
- 有的只是几天前开过一次、之后一直空挂着的登录 shell（`-zsh` / `-bash`）。

直接批量清理很容易误杀正在跑任务的会话，而逐个 `attach` 检查又很耗时。`tmux-janitor` 先帮你做一次保守的只读体检，让你一眼看清「哪些值得检查、哪些必须保留」。

---

## 安全承诺 / Safety Guarantees

- **严格只读（Strictly Read-Only）**：只执行 `tmux list-sessions -F ...` 与 `ps -axo ppid=,pid=`。**绝不**执行 `kill-session`、`detach-client`、`send-keys` 或 `capture-pane`，不会结束任何会话，也不会读取屏幕内容。
- **保守保留策略（Conservative Keep Rules）**：只有同时满足以下全部条件的会话才会标记为 `建议人工检查`（`review: true`）：
  1. 无客户端连接（`attached == 0`）
  2. 单窗口且非 grouped / linked 共享窗口（`windows == 1`）
  3. 单窗格（`panes == 1`）
  4. 窗格正常可用（非 dead、非 copy-mode）
  5. 前台命令为普通 shell（`sh`、`bash`、`zsh`、`fish`、`dash`、`ksh`、`ash`，自动兼容 macOS/Linux 登录 shell 前缀如 `-zsh`、`-bash`）
  6. 窗格进程下没有检测到子进程（`child_count == 0`）
  7. 空闲时长达到设定阈值（默认 24 小时，按 `session_created`、`session_activity`、`session_last_attached` 三者最大值计算）
- **命令仅建议、不执行**：即使加上 `--suggest-commands`，也只会打印经 `shlex.quote` 转义的 `tmux kill-session -t ...` 命令供人工确认后复制执行。
- **零第三方依赖**：仅依赖 Python 3.11+ 标准库，以及系统自带的 `tmux` 和 `ps`。

---

## 安装 / Installation

需要 Python 3.11+、macOS 或 Linux，以及已安装 `tmux` 和 `ps`。

```sh
# 方式 1：使用 pipx（推荐）
pipx install git+https://github.com/Zhangs-11/tmux-janitor.git

# 方式 2：使用 uv tool
uv tool install git+https://github.com/Zhangs-11/tmux-janitor.git

# 方式 3：使用 pip
pip install git+https://github.com/Zhangs-11/tmux-janitor.git

# 方式 4：无需安装，克隆后直接运行单文件
git clone https://github.com/Zhangs-11/tmux-janitor.git
cd tmux-janitor
python3 tmux_janitor.py --help
```

---

## 使用示例 / Usage Examples

### 常用命令

```sh
# 默认按 24 小时空闲阈值盘点，并按空闲时长从久到近排序
tmux-janitor

# 检查超过 30 分钟空闲的会话，仅展示建议人工检查的候选
tmux-janitor --hours 0.5 --only-review

# 检查指定 tmux socket（-L），并打印可复制的手动清理命令
tmux-janitor --socket work --suggest-commands

# 检查指定 socket 文件路径（-S），按会话名排序并输出 JSON
tmux-janitor --socket-path /tmp/tmux-custom.sock --sort name --json
```

### 真实输出示例（在隔离 tmux 测试服务中实测）

命令：

```sh
python3 tmux_janitor.py --socket check-demo --hours 0 --suggest-commands
```

输出：

```text
ID  会话         空闲  前台命令  判定
$0  old-shell    2s    bash      建议人工检查
$1  api-worker   1s    sleep     保留：前台不是普通 shell
$2  debug-split  1s    bash      保留：多个窗格

共 3 个会话 · 建议人工检查 1 · 保留 2

建议人工确认后执行的清理命令（本工具不会自动执行）：
tmux -L check-demo kill-session -t '$0'
```

JSON 输出（`python3 tmux_janitor.py --socket check-demo --hours 0 --json`）：

```json
[
  {
    "id": "$0",
    "name": "old-shell",
    "idle_seconds": 2,
    "idle_human": "2s",
    "windows": 1,
    "panes": 1,
    "attached": 0,
    "command": "bash",
    "child_count": 0,
    "review": true,
    "keep": []
  },
  {
    "id": "$1",
    "name": "api-worker",
    "idle_seconds": 1,
    "idle_human": "1s",
    "windows": 1,
    "panes": 1,
    "attached": 0,
    "command": "sleep",
    "child_count": 0,
    "review": false,
    "keep": [
      "前台不是普通 shell"
    ]
  },
  {
    "id": "$2",
    "name": "debug-split",
    "idle_seconds": 1,
    "idle_human": "1s",
    "windows": 1,
    "panes": 2,
    "attached": 0,
    "command": "bash",
    "child_count": 0,
    "review": false,
    "keep": [
      "多个窗格"
    ]
  }
]
```

---

## CLI 参数说明 / CLI Options

| 参数 / Flag | 说明 / Description |
| --- | --- |
| `--hours FLOAT` | 判定空闲的小时阈值，支持小数如 `0.5`（30 分钟），默认 `24`。拒绝负数、`NaN`、`inf`。 |
| `--socket NAME` | 对应 `tmux -L NAME` 指定服务名称（与 `--socket-path` 互斥）。 |
| `--socket-path PATH` | 对应 `tmux -S PATH` 指定 socket 文件路径（与 `--socket` 互斥）。 |
| `--only-review` | 仅输出标记为 `建议人工检查`（`review: true`）的候选会话。 |
| `--sort {idle,name}` | 排序方式：`idle` 按空闲时长降序（默认），`name` 按会话名升序。 |
| `--suggest-commands` | 为 `review: true` 候选打印经 `shlex.quote` 转义的 `tmux kill-session -t ...` 命令（仅打印，绝不执行）；配合 `--json` 时会在每条记录中附加 `suggested_command` 字段。 |
| `--json` | 以 JSON 数组格式输出，便于脚本或 `jq` 处理。 |
| `--version` | 显示当前版本号（`0.2.0`）。 |

---

## JSON 字段说明 / JSON Schema

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `string` | tmux 会话 ID（如 `"$0"`） |
| `name` | `string` | tmux 会话名称（`session_name`） |
| `idle_seconds` | `int` | 估算空闲秒数（已对时钟回拨做非负钳位） |
| `idle_human` | `string` | 易读空闲时长（如 `"2d 3h"`、`"45m"`、`"12s"`） |
| `windows` | `int` | 会话内的窗口数量 |
| `panes` | `int` | 当前活动窗口的窗格数量 |
| `attached` | `int` | 当前已连接的客户端数量 |
| `command` | `string` | 窗格当前前台命令（`pane_current_command`，如 `"-zsh"`、`"python3"`） |
| `child_count` | `int` | `ps` 观测到的该窗格直接子进程数量 |
| `review` | `bool` | 是否建议人工检查（`true` 表示未命中任何保留原因） |
| `keep` | `string[]` | 命中保留规则的原因列表；`review` 为 `true` 时为空数组 |
| `suggested_command` | `string \| null` | 仅在同时传入 `--json --suggest-commands` 时出现，为可手动执行的 `tmux kill-session` 命令或 `null` |

---

## 已知边界与局限 / Honest Limitations

- **双快照一致性**：`tmux list-sessions` 与 `ps` 分别采样一次，极短生命周期的子进程可能在两次调用间隙结束或启动。
- **不读取屏幕与输入缓冲区**：工具不会检查你在 shell 提示符下是否敲了一半尚未回车的命令，也不会检查历史记录或终端滚动缓冲区。
- **后台守护进程（daemonized / reparented）**：如果某个进程已经完全脱离 shell 并被 PID 1 收养，仅靠 `ppid` 进程树无法再关联回该窗格。
- **多窗口会话细节**：`tmux list-sessions` 只暴露会话级状态及当前活动窗口/窗格字段；因此只要存在多个窗口、共享/分组窗口或多个窗格，本工具都会直接保守保留，避免误判。
- **运行环境**：依赖 POSIX `ps -axo ppid=,pid=` 与 `tmux`，面向 macOS 和 Linux；Windows 上可导入 `evaluate_sessions()` 运行纯单元测试。

---

## 本地测试 / Local Development & Testing

```sh
python3 -m unittest discover -v
```

测试包含两部分：
1. **纯单元测试**：直接测试 `evaluate_sessions()`、登录 shell 识别、进程树解析、阈值边界、时钟偏移钳位、排序、命令转义与错误处理，不依赖正在运行的 tmux。
2. **隔离 tmux 集成测试**：使用独立的 `tmux -L check-<uuid> -f /dev/null` 与临时 socket 目录运行，**绝不触碰本机现有的任何 tmux 服务**，并在 `finally` 中自动清理测试服务。

提交 Issue 或反馈时，请去掉输出中的本机路径、主机名和其他敏感信息。

---

## 中英文搜索关键词 / Search Keywords

- **中文**：tmux 会话清理、tmux 空闲会话检测、tmux 只读盘点、终端会话管理、远程开发防误杀、tmux 闲置终端检查
- **English**: tmux idle sessions, tmux session cleanup, read-only tmux audit, stale tmux session finder, tmux janitor CLI, safe tmux housekeeper

---

## License

[MIT](LICENSE) © 2026 Zhangs-11
