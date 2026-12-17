# tmux-janitor

Which tmux sessions are actually idle? 多个远程开发会话同时挂着时，先找出可能闲置的终端，并解释其他会话为什么应当保留。

```sh
python3 tmux_janitor.py
python3 tmux_janitor.py --hours 48 --json
python3 tmux_janitor.py --socket work
```

需要 tmux 和 ps。在运行 tmux 服务的机器上执行。默认检查 24 小时，按创建、客户端活动和最近连接三个时间中的最大值计算。输出使用 tmux 会话 ID，可用 tmux list-sessions 查看名称。

只把未连接、单窗口单窗格、没有发现子进程的普通 shell 列为人工复核候选。不会结束会话或读取屏幕内容。SSH、编辑器和运行中的 Agent 默认保留。进程与 tmux 各自取一次快照，无法确定 shell 里是否有未提交的输入。若目标服务未运行，tmux 将返回错误。

## 运行与检查

在安装了 Python 3.11+ 和 pipx 的机器上，可直接从 GitHub 安装。

```sh
pipx install git+https://github.com/Zhangs-11/tmux-janitor.git
tmux-janitor --help
```

需要 Python 3.11 或更新版本。下载源码并进入目录后，可直接运行以下命令。

```sh
python3 tmux_janitor.py --help
python3 -m unittest -v
```

也可以用 `pipx install .` 安装命令 `tmux-janitor`。提交问题前请去掉报告中的本机路径、主机名和个人信息。
