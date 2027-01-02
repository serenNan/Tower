# 变更日志

## 2026-09-11 规则改 hook：TG 发送守卫 + 上下文 15% 提醒
- 新增 `tg_reply_guard.py`（PreToolUse，挂 TG `reply`）：带 `files` 拦截改走 `tg_send.sh`、MarkdownV2 未转义拦截、首行 `#id` 标题对台账、末尾自动补 `ctx.py` 占比；异常 fail-open
- 新增 `ctx_nudge.py`（UserPromptSubmit）：上下文 ≥15% 按 5% 档节流提醒落盘后 `/compact`
- 撤掉 `reply_format_guard.sh` 挂载（每轮注入与 CLAUDE.md 重复）
- CLAUDE.md 精简（188→78 行），compact 阈值 25%→15%；AGENTS.md 同步

## 2026-09-08 任务台账 + Telegram 置顶四象限看板 + 上下文守卫
- 新增 `tower_app/tasks.py`：永久任务编号台账，`add/set/get/list/close/sync`，全 JSON 进出
- 台账字段加 `quadrant`（q1 紧急重要 / q2 重要不紧急 / q3 紧急不重要 / q4 不重要不紧急，缺省 q2）
- `sync` 以 `herdr pane list` 为实况对账，pane 消失的任务置 `closed` + `closed_reason`
- `status.py` 每行带 `\#id`，按 pane 优先、session 兜底匹配台账
- 新增 `skills/central-hub/scripts/hub_board.py`：四象限看板，只列 running/awaiting
- 新增 `tg_board.sh`：删旧→发新→置顶更新 Telegram 置顶消息（不用 editMessageText）
- 新增 `tg_board_tick.sh` + `com.tower.tg-board.plist`：launchd 每 60 秒刷看板并跑守卫
- 新增 `hub_ctx_guard.py`：会话上下文 ≥30% 且在等 subagent 时自动发 `/compact`，冷却 20 分钟
- `tg_lint.py` 加 `--board` 模式（`--list` 行为不变）
- `agent-hub/SKILL.md` 加四节：渠道分辨、任务编号与口令、只刷看板别单发、上下文守卫
