# 终端读屏样本

`codex_pane_idle_*.ansi` 是 Codex TUI（codex-cli 0.167.2，macOS）底部输入框 `herdr pane read --source visible --ansi` 的**转义结构复刻**。
行宽已截短、提示语里的告警计数已改中性值；**输入框里的正文全是合成占位文本**（`帮我看下这条` / `[Pasted Content 42 chars]`），不含任何真实会话内容、路径或凭据。

- `codex_pane_idle_empty.ansi`：空输入框（dim 占位的 `Ask Codex to do anything`），结构照真实读屏。
- `codex_pane_idle_draft.ansi`：输入框有他人草稿时同样式正文（`\x1b[1m` 亮色，非 dim）。
- `codex_pane_idle_pasted.ansi`：长文被 TUI 折叠成 paste marker（文案取自二进制 strings：`[Pasted Content <N> chars]`）。
