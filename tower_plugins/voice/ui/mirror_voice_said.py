"""语音前台替用户发进会话的话：投递时行首带〔语音〕，会话页认出它，外框换成淡淡的青蓝紫细线，时间旁放一颗小球。
球和线的颜色都取自 mirror_voice_look.py 的总表（「正在听」那款，静止不动），总表改了这里跟着变。"""
import re

from tower_plugins.voice.ui.mirror_voice_look import BLUE, CYAN, LOOKS, PURPLE, SHINE, TINT, mix

PREFIX = "〔语音〕"
SENDER = "语音前台"
ICON = '<i class="vball" aria-hidden="true"></i>'


def tag(text):
    """投递前加记号；斜杠命令不加，加了对方就不当命令办。"""
    return text if text.startswith(("/", PREFIX)) else PREFIX + text


def split(text):
    """-> (是不是语音发的, 去掉记号的正文)"""
    return (True, text[len(PREFIX):].lstrip(" ")) if text.startswith(PREFIX) else (False, text)


def _still(paint):
    """把总表里跟着状态变的颜色定成「正在听」那几种。"""
    return re.sub(r"var\(--(?:tone-)?([abc])\)", lambda m: LOOKS["listening"][m[1]], paint)


def _skin(inside):
    """外框一根细线，从青到蓝到紫，淡淡的；里面还是自己的主题色。"""
    line = ",".join(mix(color, "var(--line)", 60) + at for color, at in ((CYAN, ""), (BLUE, " 45%"), (PURPLE, "")))
    return f"border:1px solid transparent!important;background:linear-gradient({inside} 0 0) padding-box,linear-gradient(100deg,{line}) border-box!important"


CSS = "\n".join((
    f".vball{{display:inline-block;width:16px;height:16px;margin-right:5px;border-radius:50%;vertical-align:-3px;background:{_still(SHINE)},{_still(TINT)}}}",
    f'html:not(#_s):not(#_t) body .chat .b.me.voice{{{_skin(mix("var(--acc)", "var(--sunk)", 6))}}}',
    f'html[data-chat-style="bubble"]:not(#_s):not(#_t):not(#_u) body .chat>.b.me.voice>.in{{{_skin(mix("var(--acc)", "var(--bg)", 16))}}}'))
