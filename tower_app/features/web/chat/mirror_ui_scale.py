"""mirror_ui_scale.py — 会话页对话区字号并入全站阶梯（ui_theme.TOKENS 的 --fz 系列）：正文 = --fz，其余按倍数。
整页 /s 宽屏（>=900px）用页面自己的 --fz；嵌入面板（body.emb）的 --fz 由 EMBED_FZ_JS 按父页视口宽度设。手机整页不动。"""

RULES = (
    (".b", "font-size:var(--fz);line-height:1.65"),
    (".who", "font-size:calc(var(--fz)*.8)"),
    (".in code", "font-size:.87em"),
    (".in pre code,.in pre.df", "font-size:.85em"),
    (".tw table", "font-size:calc(var(--fz)*.93)"),
    (".tl", "font-size:calc(var(--fz)*.93)"),
    (".det pre,.det .cmd,.md,.hk", "font-size:calc(var(--fz)*.8)"),
    (".tbar,.chg,.agc", "font-size:calc(var(--fz)*.9)"),
    (".more,.latest", "font-size:calc(var(--fz)*.88)"),
    (".say textarea", "font-size:calc(var(--fz)*1.05)"),
    (".saymsg,.act", "font-size:calc(var(--fz)*.85)"),
)


def _css(prefix):
    return "".join(",".join(prefix + s for s in sel.split(",")) + "{" + d + "}" for sel, d in RULES)


# --fz 本身在 ui_theme.TOKENS 定义（全站一处），这里只写会话页各元素用它的哪一档
CSS = "@media (min-width:900px){" + _css("") + "}" + _css("body.emb ")

# 嵌入面板：Tower Lite 固定 17（见 mirror_settings.HEAD）；别处父页（同源）视口 <901 取 15px，否则按 clamp(15,15+(w-901)*.0021,17)；面板拖宽或窗口变化时重算
EMBED_FZ_JS = """<script>(function(){function f(){var w=15;try{w=parent.innerWidth}catch(e){}
var b=/TowerLite\\//.test(navigator.userAgent)?17:w<901?15:Math.min(17,15+(w-901)*.0021);document.documentElement.style.setProperty("--fz","calc("+b.toFixed(2)+"px*var(--ui,1))")}
f();addEventListener("resize",f)})()</script>"""
