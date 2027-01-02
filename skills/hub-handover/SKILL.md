---
name: hub-handover
description: 总管会话本身的换代交接——写交接书、开新 tab、新会话接管、关旧 pane。用户说「换新会话」「上下文太长了」「交接总管」「开个新 tab 把进度接过去」「这个调度台会话删掉重开」时用。管的是调度台会话的生命周期换代，不是 pane 的生老病死（那是 central-hub skill），也不是调度台怎么派活（那是 agent-hub skill）。
---

# 总管换代交接

总管会话跑久了上下文堆满或出现终端异常时，换新会话接着干、不丢进度。五步走：写交接书 → 标记交接中并开新 tab → 新会话接管 → 旧会话确认 → 人确认后关旧 pane。

## 1. 写交接书

把三段内容写到 `$TEMP` 临时文件：`已闭环`、`等用户拍板`、`在跑会话`，再跑渲染脚本：

```bash
skills/central-hub/scripts/hub_handover.sh --render \
  --closed "$TEMP/closed.md" --pending "$TEMP/pending.md" --running "$TEMP/running.md"
```

产出 `.local/handoff/hub-handover-<date>.md`（模板真源 `skills/central-hub/templates/handover-template.md`）。校验点：产出文件里不应残留 `{{DATE}}` / `{{CLOSED}}` / `{{PENDING}}` / `{{RUNNING}}` 占位符。

## 2. 标记交接中 + 开新 tab

```bash
skills/central-hub/scripts/hub_handover.sh --old-pane <旧 pane id> --label "<工作总管|个人总管>" --dry-run
skills/central-hub/scripts/hub_handover.sh --old-pane <旧 pane id> --label "<工作总管|个人总管>"
```

脚本会依次：在 `.local/hub-pending.md` 顶部插一行「交接中」、在 Tower workspace 开新 tab、起新会话（不接 Telegram 插件）、喂 prompt「Read 交接书全文 → 按 §0 接管」。校验点：脚本打印新 pane id；`herdr agent list` 能看到新 agent。

## 3. 新会话接管（以交接书 §0 为准）

新会话按交接书 §0 依次执行：
1. 读 `AGENTS.md` + `skills/agent-hub/rules/hub.md` + `work.md`（或 `personal.md`，都先读主仓库 `.local/private/rules/` 那份，没有才读公开模板）；
2. 重读 `tasks.py list` 核对在跑会话；
3. 确认 pane / tab / `/rename` 三处名称一致，并在 `.local/mirror-pins.json` 原地替换旧 pane 排位；
4. 在 `.local/hub-pending.md` 顶部写「接管完成 HH:MM」并 `msg.py say <旧 pane id> "接管完成"`。

不建 `CronCreate`，不擅自开 `Monitor`，不接 Telegram 文字交互。

## 4. 旧会话确认

等新会话发来「接管完成」，或看到 `.local/hub-pending.md` 顶部出现「接管完成」。

## 5. 关旧 pane

```bash
herdr pane close <旧 pane id>
```

**这一步由用户确认后执行，脚本只打印命令不代劳。**

## 失败处理

- `--render` 报缺参数 → 三个内容文件都必须提供。
- 新 tab 起来但 agent 卡在输入框没回车 → `herdr agent send-keys <agent名> Enter`。
- 新会话接管失败 → **别关旧 pane**，关掉新 tab，旧会话继续用。

## 别做的事

- 别在新会话没确认接管前关旧 pane。
- 别在交接书里写死旧的 Telegram / `CronCreate` / `space` / 手动派活细节（规则真源只在 `AGENTS.md` 与 `skills/agent-hub/rules/*.md`）。
- 别把显示名写成「总管 (herdr)」——只用「工作总管」或「个人总管」。
