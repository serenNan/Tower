"""mirror_ledger_title_ui.py — 标题区共用样式（只剩布局）。

标题改名入口已下线：台账行、会话页头都不再有可点/可键盘触发的改名入口，
也没有编辑弹窗。这里只留会话页标题区的布局规则：
`#sw` 是切换会话的原生按钮，外面包一层 `.swwrap`，让它在顶栏里撑开并带省略号。
写接口 `POST /ledger/title` 仍在（见 mirror_ledger_title_api），只是网页上不再提供入口。
"""

CSS = """
.swwrap{display:flex;align-items:center;flex:1;min-width:0}
.swwrap>.sw{flex:1;min-width:0}
"""
