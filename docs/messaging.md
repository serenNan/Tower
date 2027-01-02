# 跨客户端消息

[← 回到首页](../README.md)

用于 **OpenCode↔Codex、Claude↔Codex、Claude↔OpenCode，以及同客户端之间（OpenCode↔OpenCode、Codex↔Codex）**；只有 Claude 会话之间继续用内置 SendMessage，本入口会在写消息前拒绝 Claude→Claude。Herdr 继续管理窗口，MCP 提供角色发现、持久收件箱和回复。

## 直发：`msg.py say`（Claude→Codex/DS 首选）

```zsh
python3 ~/Projects/Tower/bin/msg.py say <herdr pane id 或 agent 名> "正文"
```

一条命令把信封直接打进对方终端（等价 `herdr agent prompt`，实测 ~0.45 秒），**不入库、不走桥、没有 queued/submitted/unknown 状态机**；信封只写「谁发的 + 正文 + 回给谁的命令」，没有 message_id、没有 ACK 提示。代价是用户接受过的：对方离线就等于丢，对方输入框里已有草稿会和信封拼在一起；命令返回 0 就是已提交，非 0 才是失败。Claude→Claude 仍用原生 SendMessage，同 runtime 之间仍可用下面的 MCP。

信封格式是约定，只在 `tower_app/agent_message_say.py` 的 `FROM` / `FROM_PANE` / `REPLY` 三个常量里定义一次：`envelope()` 按它拼，`parse_envelope()` 按它拆。看板会话页靠 `parse_envelope()` 认出别的 agent 发来的消息，折叠成一行「来自 名字」而不画成「你」的气泡（`mirror_bubbles.PEER_MSG_MODE`：`fold` 默认 / `card` / `hide`）。改格式只改这三个常量，改完跑 `python3 -m unittest tests.test_agent_message_say tests.test_mirror_peer_message`；别在别处另写正则，否则看板会静默退回「你」的气泡。

## MCP 的 `send_message` 也默认直发

`send_message` / `reply_message` 内部走同一条直发路径（工具名、参数、返回字段都不变，四处 MCP 配置不用改）：**不写 messages 表、不走投递桥、没有 queued/submitted/unknown 状态机**。返回的 `delivery` 只有 `submitted`（命令成功）和 `failed`（`detail` 写失败一行），`id` 是新生成的 uuid，`created_at`/`read_at`/`ack_at` 只是占位（后者恒为 None）。好处是一条消息从 1.65 秒降到 0.45 秒，也不再触发对方多一轮回执注入；代价同上：对方离线即丢，草稿会拼字。

直发按 `(sender, idempotency_key)` 落盘去重：24 小时内同键同内容只真发一次，第二次不重发、返回首次那条的 `id` 和 `detail="直发（幂等命中，未重发）"`；同键而内容或收件人变了报冲突。只在确认送到后才记下，失败可原样重试；记录写不进（库锁等）只记日志，不影响发送。记录在同一个 SQLite 的 `direct_keys` 表，不进 `messages` 表。

回退与边界：
- 环境变量 `TOWER_MSG_LEGACY=1` 时 `send_message` 走原来的整条旧路径（入库 + 桥 + 状态机），开关在调用时读。
- `reply_message` 只对**消息库里已有的旧消息**保留原行为；直发的消息没有 message_id，会明确报错并提示改用 `msg.py say <对方 pane> "<正文>"`。
- `get_inbox` / `acknowledge_message` / `get_message_status` / `resolve_delivery` 仍读写消息库，直发的消息不会出现在里面（`direct_keys` 只记幂等键，不是消息）。
- **MCP 是常驻进程**：合一入口 `tower` 发现代码更新后会自检并原地换新（空闲时一两分钟内生效，会话不用重连；新代码有错就继续用旧的，记在 `.local/failures.log`）。本功能之前就启动的会话、以及单独入口，仍要重启或 `/mcp` 重连才会加载新代码。

入口使用官方 Python SDK `mcp==1.26.0` 的 v1 FastMCP。本机已有 SDK，本次无需安装；普通 Tower、消息核心和 SQLite 存储仍只依赖标准库。其他环境需使用包含该可选 SDK 的 Python，不要把 SDK 加入 Tower 启动必需依赖。

工具：`list_agents(include_offline=false)`（默认只列在线会话；要找离线会话，如给离线会话留言，传 `include_offline=true`）、`register_agent(name)`、`send_message(to,text,idempotency_key)`、`reply_message(message_id,text,idempotency_key)`、`get_inbox(limit=50,mark_read=true,unread_only=true,include_delivered=false)`（默认不返回已注入对方终端的消息；漏看时传 `include_delivered=true` 找回）、`acknowledge_message(message_id)`、`get_message_status(message_id)`。工具没有 sender/runtime 参数；每个 MCP 进程只代表自己的真实 session id。收件人用完整 sid 或唯一精确别名，重名拒绝、不按前缀猜。

从任意工作目录启动时显式加入源码路径，避免依赖客户端 cwd。**下面示例里的 `<repo>` 是 Tower 仓库根，须指向包含本变更的 checkout；尚未合并时用对应 worktree 路径。** Python 也应选装有 SDK 的解释器。

```zsh
python3 -c 'import sys; sys.path.insert(0, "<repo>"); from tower_app.tower_mcp import main; raise SystemExit(main())'
```

身份优先级是 `--session` → `TOWER_AGENT_SESSION` → 父进程链上的 `-s/--session` → 继承的 `HERDR_PANE_ID` 匹配唯一已发现会话。父进程回退用于宿主不转发 pane 环境的情况（例如经 launchd 拉起的进程），会向上查进程链找 opencode/codex 自带的会话 id。未显式给 sid 时启动不解析，每次工具调用再解析；仍匹配不到就在该次调用返回原因和怎么办，不猜角色名。若宿主既没传环境变量、父链也查不到，在命令末尾加 `--session <真实session-id>`；pane id 不能充当 sid。每次业务调用和投递前仍检查身份，旧 pane 换人不会自动迁移收件箱。

本机已在全局 `~/.config/opencode/opencode.json` 接入 OpenCode、`~/.codex/config.toml` 接入 Codex；Claude 不装 MCP，用 `msg.py` 命令行。以下是其他环境接入时的局部配置模板。所有会话应指向同一数据库绝对路径。配置格式依据 [Codex MCP](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)、[OpenCode MCP](https://opencode.ai/docs/mcp-servers/) 与 [Claude Code MCP](https://code.claude.com/docs/en/mcp)。

Codex：项目 `.codex/config.toml`，显式转发 pane 环境变量。

```toml
[mcp_servers.tower]
command = "/opt/homebrew/bin/python3"
args = ["-c", "import sys; sys.path.insert(0, '<repo>'); from tower_app.tower_mcp import main; raise SystemExit(main())"]
env_vars = ["HERDR_PANE_ID"]

[mcp_servers.tower.env]
TOWER_AGENT_MESSAGES_DB = "<repo>/.local/agent-messages.sqlite3"
```

OpenCode：项目 `opencode.json`；需从对应 Herdr pane 启动，让进程继承 `HERDR_PANE_ID`。

```json
{
  "mcp": {
    "tower": {
      "type": "local",
      "command": ["/opt/homebrew/bin/python3", "-c", "import sys; sys.path.insert(0, '<repo>'); from tower_app.tower_mcp import main; raise SystemExit(main())"],
      "environment": {"TOWER_AGENT_MESSAGES_DB": "<repo>/.local/agent-messages.sqlite3"},
      "enabled": true
    }
  }
}
```

Claude Code 用命令行入口，不装 MCP（下方 `.mcp.json` 模板仅留档）。身份同上，在 Herdr pane 里调用即可；除 `say` 外都输出 JSON，出错退出码 2。`say` 例外：输出中文纯文本一行（成功 `已发 → <to>`，失败 `发送失败：<原因>` 到 stderr），发送失败退出码 1、参数错误退出码 2；正文以 `-` 开头或多个词都照收，按空格拼成一条：

```zsh
python3 ~/Projects/Tower/bin/msg.py say <pane或herdr名> "正文"             # 直发：不入库、无回执
python3 ~/Projects/Tower/bin/msg.py list                                  # 在线 agent
python3 ~/Projects/Tower/bin/msg.py send <sid或别名> "正文" [--key 幂等键]  # reply <message_id> "正文" 同理
python3 ~/Projects/Tower/bin/msg.py inbox [--peek] [--all] [--include-delivered]   # status/ack <message_id>
python3 ~/Projects/Tower/bin/msg.py set-pane-parent <子pane> [--parent-pane <父pane>]  # 默认父为自己
```

Claude Code MCP 模板：项目 `.mcp.json`；同样由所在 pane 继承环境，只用于跨客户端通信。

```json
{
  "mcpServers": {
    "tower": {
      "type": "stdio",
      "command": "/opt/homebrew/bin/python3",
      "args": ["-c", "import sys; sys.path.insert(0, '<repo>'); from tower_app.tower_mcp import main; raise SystemExit(main())"],
      "env": {"TOWER_AGENT_MESSAGES_DB": "<repo>/.local/agent-messages.sqlite3"}
    }
  }
}
```

两边 `register_agent` 登记不同别名后，发送方调 `send_message`，收件方调 `get_inbox`（默认只取未读且未成功注入终端的，`include_delivered=true` 连已注入的一起取，`unread_only=false` 查历史；`read_at` 是经收件箱取走的时间）、`acknowledge_message` 或 `reply_message`。同一 sender 的同一幂等键与相同内容不重复投递（直发 24 小时内）；键相同而内容变了会报冲突。

消息先入 SQLite 再提交。`queued` 是待投递，`submitted` 仅是 Herdr 提交成功，`unknown` 是无法确认是否已提交，`failed` 是确定失败；读取时间 `read_at` 和确认收件 `ack_at` 另计，均不代表业务完成。离线队列和 unknown 不会后台自动重发；协议并不保证模型忙时立刻收到或自动唤醒。以上状态机只在 `TOWER_MSG_LEGACY=1` 或回复库里的旧消息时生效。

## 收工自动通知（NOTIFY）

会话空闲时由 OpenCode 的 `session.idle` 钩子触发，扫最后一段回复里的 `NOTIFY:` 行自动发出，不依赖模型临场记得调工具：

```
NOTIFY: <收件人> <内容>
```

- 收件人写完整 session id 或唯一别名；内容取该行剩余部分，不跨行
- 同一轮重复写同一 (收件人, 内容) 只发一次；幂等键由 session id + 收件人 + 内容哈希得出
- 本轮已用 `msg.py say` 手发给父会话（`$TMPDIR/tower-say/<pane>.jsonl` 里有晚于本轮起点的标记）就不再追加父通知，避免同一结果推两遍；NOTIFY 行不受影响
- 实现：`skills/central-hub/scripts/auto_notify.py`（解析与派发）→ `agent_message_notify_send.py`（真实发送）
- 失败一律静默，不影响看板写入和会话继续；对方离线时消息留库，等它下次启动 `get_inbox` 取
- 局限：模型没写 `NOTIFY:` 就发不出；不保证送达时机，也不做双向确认

协议回归（临时数据库、模拟发现/投递，绝不操作真实 Herdr）：

```zsh
python3 -m unittest tests.test_agent_message_mcp tests.test_agent_message_mcp_binding
```

测试让多个独立 stdio MCP 进程共享临时数据库，覆盖 OpenCode↔Codex 往返、线程、已读/ACK、幂等和 Claude→Claude 拒绝。它证明本服务协议和持久化协同；真实三个客户端的配置加载、忙/闲唤醒及网络/终端故障仍须单独实测，不能将 mock 成功当作真实宿主已接通。

真实 OpenCode↔Codex MCP smoke（会调用当前默认模型）：`python3 tests/manual_agent_message_clients.py`；每阶段最多 120 秒，运行数据与脱敏事件只放系统 TEMP。
修复宿主参数后可定向续测：`python3 tests/manual_agent_message_clients.py --resume-temp '<上次输出的TEMP目录>'`，复用原消息库，从独立 Codex 测试 thread 继续，不重复 OpenCode 初始化。
脚本仅对 TEMP 数据库的 FakeTransport fixture 开放七个 Tower 工具；Codex 按工具设置 `approval_mode="approve"`，其他 MCP 关闭，shell/文件/其他审批请求拒绝，不修改全局配置或接管现有会话。
生产配置模板仍保留宿主的正常交互审批；上述预授权只适用于隔离测试。此 smoke 验证真实客户端 MCP 收发与 ACK，不验证真实 Herdr 投递、主动唤醒或 Claude 的跨客户端收发。
