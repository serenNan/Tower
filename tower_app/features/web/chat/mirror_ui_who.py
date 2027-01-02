"""mirror_ui_who.py — 会话页「一问一答」更好认：用户气泡强调色浅底 + 左色条 + 「你 · 时间」小字（标签由 mirror_sessions._bubble 出），
AI 每轮回复开头一条淡分隔和「Claude」小字（turns() 在 deco 里跑，长轮询新消息/翻旧页后重算）；转发块（.peer）不受影响。
JS 并进 mirror_sessions_ui.JS 的闭包（共用 c）。"""

WHO_CSS = r""".b.me{background:color-mix(in srgb,var(--done) 12%,var(--bg));border:1px solid color-mix(in srgb,var(--done) 26%,transparent);border-left:3px solid var(--done);border-radius:14px;padding:6px 14px 8px}
.wm{margin-bottom:1px;font-size:var(--fz-xs);font-weight:600;color:color-mix(in srgb,var(--done) 78%,var(--fg))}
.b.ai.t1{position:relative;margin-top:4px;padding-top:1.6em;border-top:1px solid var(--line)}
.b.ai.t1::before{content:"Claude";position:absolute;left:2px;top:.4em;font-size:var(--fz-xs);font-weight:600;letter-spacing:.02em;color:var(--faint)}"""

WHO_JS = r"""
function turns(){if(!c)return;var f=false;[].forEach.call(c.children,function(e){if(e.classList.contains("me"))f=true;else if(e.classList.contains("ai")){e.classList.toggle("t1",f);f=false}})}  // 每轮提问后的第一条 AI 回复加分隔
"""
