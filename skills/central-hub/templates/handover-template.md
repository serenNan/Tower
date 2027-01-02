# 总管交接书（{{DATE}}，旧会话 <旧会话 id> → 新会话）

你是「工作总管 / 个人总管」（cwd `~/Projects/Tower`，按本会话实际角色执行）。旧会话上下文过长或需换代，旧 pane `<旧 pane id>` 在你确认接管后由人确认关闭。

## 0. 接管第一件事（按序）

1. **读最新规则**：按 `AGENTS.md` 总管强制入口，完整读取 `skills/agent-hub/rules/hub.md` + 对应角色专属规则（工作总管读 `work.md`，个人总管读 `personal.md`；先读主仓库 `.local/private/rules/` 那份，没有才读公开模板）。规则真源以这几份文件为准，不在交接书里重复抄写。
2. **重读实时台账**：跑 `python3 ~/Projects/Tower/tower_app/tasks.py list`，以磁盘实时台账为准核对在跑会话，不凭旧记忆。
3. **三处改名与置顶**：确认 pane、tab、`/rename` 均为「工作总管」或「个人总管」；在 `.local/mirror-pins.json` 中用新 pane 原地替换旧 pane 的排位（不追加到末尾）。
4. **登记接管完成**：在 `.local/hub-pending.md` 顶部写入一行 `接管完成 HH:MM`，并用 `python3 ~/Projects/Tower/bin/msg.py say <旧 pane id> "接管完成"` 通知旧会话。
5. **明确不做**：不接 Telegram 文字交互，不建 `CronCreate` 定时巡检，不擅自建 `Monitor`（仅用户明确要求时开）；开线统一走 `open_line.py`（默认会话自己干，不写死模型，不把模板头 `cat` 进 `--brief-file`）。

## 1. 已闭环（不用再管）

{{CLOSED}}

## 2. 等用户拍板（原话回什么 → 做什么）

{{PENDING}}

## 3. 在跑 / 留着的会话

{{RUNNING}}
