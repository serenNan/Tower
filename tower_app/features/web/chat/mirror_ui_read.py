"""mirror_ui_read.py — 对话页正文在手机上的阅读优化（只有 CSS）：表格列不被挤成竖条、代码块沿用横滑、行内 code 换行、
列表缩进收窄、「AWAITING:」小卡片。手机窄屏（≤600px）才生效的部分放在媒体查询里，iPad / 桌面保持原样。"""

from tower_app.features.web.chat.mirror_awaiting import CSS as AWAIT_CSS

READ_CSS = """.in code,.in a{overflow-wrap:anywhere}
.tw th,.tw td{min-width:5.5em;word-break:normal;overflow-wrap:break-word}.tw td{min-width:6em}
.tw{-webkit-overflow-scrolling:touch;touch-action:pan-x pan-y}
.aw,.aw-others{display:flex;flex-direction:column;gap:2px;padding:9px 12px;border:1px solid var(--youline);border-left:4px solid var(--you);border-radius:10px;background:var(--yousoft)}
.aw b,.aw-others b{font-size:12px;font-weight:650;color:var(--you);letter-spacing:.02em}.aw span,.aw-others span{font-size:14.5px;line-height:1.5}
.aw-others{border-color:color-mix(in srgb,var(--oth) 35%,var(--bg));border-left-color:var(--oth);background:color-mix(in srgb,var(--oth) 10%,var(--bg))}.aw-others b{color:var(--oth)}
@media (max-width:600px){
.in ul,.in ol{padding-left:1.15em}.in li ul,.in li ol{padding-left:1em}
.tw table{font-size:13px}.tw th,.tw td{padding:6px 9px}}"""

READ_CSS += AWAIT_CSS
