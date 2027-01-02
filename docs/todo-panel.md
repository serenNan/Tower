# 会话待办面板

[← 回到首页](../README.md)

让会话自己维护任务清单，会话页对话流末尾那张卡就显示它。两条命令装好，不用手写配置：

```zsh
./tower setup list                          # 有哪些配置项、这台机器上每个宿主装没装
./tower setup enable tower todo-nudge       # 装（只装本机已有的宿主；加 --dry-run 先看要改什么）
./tower setup disable tower                 # 卸（只删自己加的那条，别人配的不动）
./tower setup status --json                 # 机器可读状态，看板「工具开关」面板读它
```

（等价写法 `python3 bin/setup.py <子命令>`，`./tower setup` 就是转给它。）

装完 **Codex 里敲一次 `/hooks`**，审核并信任新加的 hook 才生效（`setup status` 会标「待信任」）。pi 装了扩展要重启 pi 会话。Claude Code 的 hook 改完在新会话里生效。

## 配置项清单

`tower_app/features/sessions/todo/setup_items.json` 是唯一真源：每项写 `id / kind(mcp|hook) / title / why / requires / marker`，以及 `per_host` 里每个宿主怎么注册（JSON 路径、Codex 走 CLI、pi 扩展软链）。字符串里的 `{repo}` `{python}` `{script}` 安装时替换成本机实际值。加新的 MCP 或 hook 只往清单加一项，安装代码不用改。

现在的内容：

| id | 类型 | 干什么 |
|---|---|---|
| `tower` | MCP | 一个进程三组工具：`todo_write` 写清单（看板会话页出卡片）；`task_add` / `task_doing` / `task_waiting`（在等回复：等用户本人填 `who=user`，看板紫色「等你操作」；等客户/别人填 `who=other`，蓝色「等别人」）/ `task_done` 等写「要交付的几件大事」（右栏「任务」卡，一件大事整体做完才勾）；`send_message` 等跨会话消息与父子登记 |
| `todo-nudge` | hook | 一轮里第 3 次工具调用后还没调过 `todo_write`，就在工具结果后附一句提醒；每轮最多一次，不挡停 |

`todo-nudge` 依赖 `tower`：只装提醒不装清单时 `enable` 会提示（提醒要真能列清单才有意义）。两家共用 `skills/central-hub/scripts/todo_nudge.py`，Claude / Codex 走 `PostToolUse` + `UserPromptSubmit`，pi 走 `tool_result` + `input` 扩展。

## 工具面

`tower_app/tower_mcp.py` 是纯标准库 stdio 入口，一个进程同时注册消息、待办、任务三组工具（旧的 `agent_message_mcp` / `todo_mcp` / `goal_mcp` 单独入口仍可用）。待办工具两个：`todo_write(todos)` 整份替换清单（每项 `{content, status: pending|in_progress|completed, activeForm, owner}`，`owner` 可选，填正在做这一项的子会话 herdr agent 名，卡片上会标出「谁在做」并只按那个子会话忙闲转圈）、`todo_read()` 读回当前清单。不带 `owner` 的 `in_progress` 最多 1 条，带 `owner` 的可并行多条（同一个 `owner` 最多 1 条），最多 50 条，文字截断到 300 字。

清单落盘在**仓库根**的 `.local/todos/<session-id>.json`，仓库根走 `git rev-parse --git-common-dir`，所以 worktree 里跑的会话也写到主仓库同一份，镜像页读的就是这份；`TOWER_TODOS_DIR` 可整体改目录（测试/预览用）。会话 id 解析顺序与消息 MCP 一致（`--session` → `TOWER_AGENT_SESSION` → 父进程链 → `HERDR_PANE_ID` 匹配唯一已发现会话），拿不到就报错，不猜。

Codex 上 `setup` 不调 `codex mcp add`（它会重排整份 `config.toml`、抹掉注释），而是按 TOML 文本只增删 `[mcp_servers.tower]` 那一节，别人的键、注释、顺序原样留着；已经是期望状态就不写盘。

装进去的 `<repo>` 是主仓库路径（`git rev-parse --git-common-dir` 得出），不是 worktree——worktree 删掉后清单 MCP 就连不上。要改装哪个仓库用 `TOWER_SETUP_REPO`，改装哪个解释器用 `TOWER_SETUP_PYTHON`。

## 手动配置（不想用 setup 时）

Claude Code `~/.claude.json`、pi `~/.pi/agent/mcp.json`：

```json
{
  "mcpServers": {
    "tower": {
      "type": "stdio",
      "command": "/opt/homebrew/bin/python3",
      "args": ["-c", "import sys; sys.path.insert(0, '<主仓库>'); from tower_app.tower_mcp import main; raise SystemExit(main())"]
    }
  }
}
```

Codex `~/.codex/config.toml`（`env_vars` 转发 pane id，身份才认得出来；`default_tools_approval_mode` 让它不用每次点同意，只写本会话的清单文件）：

```toml
[mcp_servers.tower]
command = "/opt/homebrew/bin/python3"
args = ["-c", "import sys; sys.path.insert(0, '<主仓库>'); from tower_app.tower_mcp import main; raise SystemExit(main())"]
env_vars = ["HERDR_PANE_ID"]
default_tools_approval_mode = "approve"
```

OpenCode `~/.config/opencode/opencode.json`（或仓库内 `opencode.json`）：

```json
{
  "mcp": {
    "tower": {
      "type": "local",
      "command": ["/opt/homebrew/bin/python3", "-c", "import sys; sys.path.insert(0, '<主仓库>'); from tower_app.tower_mcp import main; raise SystemExit(main())"],
      "enabled": true
    }
  }
}
```

## 测试

```zsh
python3 -m unittest tests.test_todo_nudge tests.test_todo_nudge_claude tests.test_todo_nudge_extension tests.test_todo_setup
```

安装器测试全程在临时 HOME 里跑、宿主 CLI 全部 mock，不读改本机真配置。
