"""机器人头像的画法：气泡（来自 App 标志）是矢量，颜色只用主题变量，换皮肤跟着变；星球是真实贴图做的图片。

--t 是主色、--u 是配色。渐变和裁剪要编号，这里统一写成 QID，放进页面时再换成各自的，免得同一页互相串色。"""
import functools
import hashlib
from pathlib import Path

INK, T, U = "#14121f", "var(--t)", "var(--u)"


def _mix(a, p, b):
    return f"color-mix(in srgb,{a} {p}%,{b})"


BLUSH = "var(--bq-k)"
HI, LOW, DEEP, PALE = _mix(T, 45, "#fff"), _mix(T, 68, INK), _mix(T, 30, INK), _mix(T, 16, "#fff")

# 用途（编辑弹窗里的「图案」）-> 主色、配色：p 紫 b 蓝 g 绿 o 橙 k 粉 c 青
TONES = {"briefcase": "pc", "compass": "cp", "rocket": "gc", "file-text": "ob", "radar": "bc", "calendar": "kp", "server": "bp", "home": "pk",
         "wallet": "og", "heart-pulse": "gb", "mic": "ck", "pen-tool": "ko", "cpu": "bg", "sparkles": "po", "wrench": "gp", "bot": "cb"}


def _p(d, fill, more=""):
    return f'<path d="{d}" style="fill:{fill};{more}"/>'


def _r(x, y, w, h, r, fill, more=""):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" style="fill:{fill};{more}"/>'


def _o(x, y, r, fill, more=""):
    return f'<circle cx="{x}" cy="{y}" r="{r}" style="fill:{fill};{more}"/>'


def _e(x, y, a, b, fill, more=""):
    return f'<ellipse cx="{x}" cy="{y}" rx="{a}" ry="{b}" style="fill:{fill};{more}"/>'


def _l(d, color, width, more=""):
    return f'<path d="{d}" style="fill:none;stroke:{color};stroke-width:{width};stroke-linecap:round;stroke-linejoin:round;{more}"/>'


def _g(angle, x, y, body):
    return f'<g transform="rotate({angle} {x} {y})">{body}</g>'


def _star(x, y, r, fill):
    k = r * .2
    return _p(f"M{x} {y - r}Q{x + k:g} {y - k:g} {x + r} {y}Q{x + k:g} {y + k:g} {x} {y + r}Q{x - k:g} {y + k:g} {x - r} {y}Q{x - k:g} {y - k:g} {x} {y - r}z", fill)


# ---- 气泡：标志里的聊天气泡，点变成眼睛 ----
_BODY = "M33 19H67Q94 19 94 45V57Q94 83 67 83H51Q43 86 34 95Q27 100 27 91V82.5Q6 79 6 57V45Q6 19 33 19z"
_TRIM = "url(#QID.u)"  # 配件的颜色，上亮下深


def _eye(st, x, y, r=7.2):
    if st == "running":
        return _l(f"M{x - r} {y + 3}q{r} -{r * 1.7:g} {r * 2} 0", INK, 5)
    if st in ("sleeping", "offline"):
        return _l(f"M{x - r} {y - 1}q{r} {r * 1.3:g} {r * 2} 0", INK, 4.5)
    k = r * (1.18 if st == "waiting" else 1)
    return (_e(x, y, f"{k:g}", f"{k * 1.16:g}", INK) + _o(f"{x + k * .3:g}", f"{y - k * .42:g}", f"{k * .38:g}", "#fff") + _o(f"{x - k * .32:g}", f"{y + k * .46:g}", f"{k * .19:g}", "#fff", "opacity:.75"))


def _two(st, y=50, d=17):
    blush = "".join(_e(50 + s * (d + 12), y + 11, 6, 3.8, BLUSH, "opacity:.6") for s in (-1, 1))
    return blush + _eye(st, 50 - d, y) + _eye(st, 50 + d, y)


def _mouth(st, y=62):
    if st == "waiting":
        return _e(50, y + 2, 3.6, 4.4, INK)
    return _p(f"M42 {y - 1}h16a8 8 0 0 1-16 0z", INK) if st == "running" else _l(f"M45 {y}q5 4.5 10 0", INK, 3.6)


def _coin_eyes(st):
    def one(x):
        shut = st in ("running", "sleeping", "offline")
        return _o(x, 48, 12.5, U) + (_eye(st, x, 48, 6) if shut else _l(f"M{x - 4.5} 41.5l4.5 6 4.5-6M{x} 47.5v8M{x - 4.5} 50h9", INK, 3))
    return one(31) + one(69) + _mouth(st, 66)


def _terminal(st):
    if st in ("sleeping", "offline"):
        return _l("M29 53h12M59 53h12", HI, 5)
    return _l("M31 44l9 8-9 8", U, 5.5) + (_r(50, 42, 9, 19, 2, U) if st == "running" else _l("M51 60h17", U, 5.5))


# 每个用途：气泡后面的、压在气泡上的、脸（None 是普通的两只眼睛加嘴）
_BUBBLES = {
    "briefcase": (_p("M27 25L22 3 37 13 50 0 63 13 78 3 73 25z", _TRIM) + _o(50, 12, 3, INK), "", None),
    "compass": (_l("M50 24V13", HI, 4.5) + _star(50, 10, 11, _TRIM), "", None),
    "rocket": (_p("M36 26Q38 8 50 1Q62 8 64 26z", _TRIM) + _o(50, 16, 4.5, INK), _p("M8 60L0 76 12 73zM92 60L100 76 88 73z", _TRIM), None),
    "file-text": ("", "", lambda st: _two(st, 43) + _r(27, 56, 46, 5, 2.5, INK) + _r(27, 66, 30, 5, 2.5, INK)),
    "radar": ("", "", lambda st: _eye(st, 33, 50) + _o(65, 49, 14, _mix("#fff", 45, "transparent"), f"stroke:{INK};stroke-width:4.5") + _eye(st, 65, 49) + _l("M75 60l8 9", INK, 5)),
    "calendar": ("", _p("M66 22h15v25l-7.5-6-7.5 6z", _TRIM), lambda st: _two(st, 54, 16) + _mouth(st, 67)),
    "server": (f'<g transform="translate(9 -13) scale(.92)">{_p(_BODY, LOW)}</g>', "", None),
    "home": ("", _p("M50 82L33 72v20zM50 82L67 72v20z", _TRIM) + _o(50, 82, 5, INK), lambda st: _two(st, 46) + _mouth(st, 58)),
    "wallet": ("", "", _coin_eyes),
    "heart-pulse": ("", "", lambda st: _two(st, 43) + _l("M22 65h16l5-9 8 16 6-11 3 4h18", INK, 4.5)),
    "mic": (_l("M12 48Q12 8 50 8T88 48", U, 6.5), _r(0, 38, 15, 28, 7.5, _TRIM) + _r(85, 38, 15, 28, 7.5, _TRIM), None),
    "pen-tool": ("", _g(-28, 82, 22, _r(75, 2, 13, 30, 2, _TRIM) + _p("M75 32h13l-6.5 12z", PALE) + _p("M79.3 40h4.4l-2.2 4z", INK)), None),
    "cpu": ("", _r(17, 31, 66, 42, 11, DEEP), _terminal),
    "sparkles": (_g(-24, 24, 24, _e(24, 18, 9, 14, T)) + _g(24, 76, 24, _e(76, 18, 9, 14, T)), "", None),
    "wrench": (_l("M50 24V14", T, 4.5) + _p("M50 15Q44 0 27 5Q32 20 50 15zM50 15Q56 0 73 5Q68 20 50 15z", _TRIM), "", None),
    "bot": (_l("M34 24L27 9M66 24L73 9", HI, 4.5) + _o(27, 8, 6, _TRIM) + _o(73, 8, 6, _TRIM), "", None),
}


def _fade(name, kind, *stops):
    return f'<{kind[0]}Gradient id="{name}" {kind[1]}>' + "".join(f'<stop offset="{at}" style="stop-color:{c}" stop-opacity="{o}"/>' for at, c, o in stops) + f"</{kind[0]}Gradient>"


_DOWN, _GLOW = ("linear", 'x1="0" y1="0" x2="0" y2="1"'), ("radial", 'cx=".5" cy=".5" r=".5"')
_SHADES = (_fade("QID", ("radial", 'cx=".36" cy=".2" r=".95"'), (0, _mix(T, 34, "#fff"), 1), (.45, _mix(T, 84, "#fff"), 1), (1, _mix(T, 88, INK), 1))
           + _fade("QID.u", _DOWN, (0, _mix(U, 58, "#fff"), 1), (1, _mix(U, 88, INK), 1))
           + _fade("QID.h", _DOWN, (0, "#fff", .75), (1, "#fff", 0))
           + _fade("QID.g", _GLOW, (.62, T, .34), (1, T, 0)))


def _bubble(icon, st):
    back, front, face = _BUBBLES[icon]
    glow = "" if st in ("sleeping", "offline") else _e(50, 52, 58, 50, "url(#QID.g)")
    return (_SHADES + glow + (f'<g transform="translate(0 -3)">{back}</g>' if back else "") + _p(_BODY, "url(#QID)")
            + _p("M90 52V57Q90 79 67 79H50", "none", f"stroke:{_mix(U, 60, '#fff')};stroke-width:2.2;stroke-linecap:round;opacity:.3")  # 右下一道配色反光
            + _p("M33 23H67Q84 23 88 36Q78 31 66 31H34Q22 31 12 36Q16 23 33 23z", "url(#QID.h)")
            + front + (face(st) if face else _two(st) + _mouth(st)))


# ---- 星球：在跑的带一颗小卫星 ----
# 用途 -> 哪颗星球；图在 planets/，来源和许可见根目录 THIRD_PARTY_NOTICES.md
PLANETS = {"briefcase": "moon", "compass": "earth", "rocket": "mars", "file-text": "jupiter", "radar": "night", "calendar": "saturn", "server": "neptune", "home": "venus",
           "wallet": "magma", "heart-pulse": "makemake", "mic": "uranus", "pen-tool": "eris", "cpu": "haumea", "sparkles": "sun", "wrench": "ceres", "bot": "mercury"}
_PICS = Path(__file__).with_name("planets")


def planet_path(name):
    return _PICS / f"{name}.webp" if name == "satellite" or name in PLANETS.values() else None


@functools.lru_cache(maxsize=32)
def _pic(name, cls):
    """地址带上内容编号：图换了地址就换，浏览器可以一直存着。"""
    mark = hashlib.sha256(planet_path(name).read_bytes()).hexdigest()[:8]
    return f'<img class="{cls}" src="/bots/planet?f={name}&amp;v={mark}" alt="" draggable="false">'


def _planet(icon, st):
    name = PLANETS[icon]
    around = _pic("earth" if name == "moon" else "satellite", "bt-moon") if st == "running" else ""  # 月球自己由小地球绕
    return _pic(name, "bt-art") + around


@functools.lru_cache(maxsize=256)
def draw(style, icon, state="online"):
    """-> 一段 html；气泡是 svg，编号位置写着 QID，由调用的一方换掉；星球是图片。"""
    if style == "planet":
        return _planet(icon, state)
    main, pair = TONES[icon]
    return f'<svg class="bt-art" viewBox="0 0 100 100" aria-hidden="true" style="--t:var(--bq-{main});--u:var(--bq-{pair})">{_bubble(icon, state)}</svg>'
