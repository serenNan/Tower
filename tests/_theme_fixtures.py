"""测试专用：直接从 tower_themes/ 读取真实主题文件，供皮肤/配色对比度与布局回归测试使用。"""
import re
from pathlib import Path
from types import SimpleNamespace


class _Box(SimpleNamespace):
    def __hash__(self):
        return id(self)

ROOT = Path(__file__).resolve().parents[1]
THEMES_DIR = ROOT / "tower_themes"


def split_selectors(text):
    out, buf, depth = [], [], 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf:
        out.append("".join(buf).strip())
    return [s for s in out if s]


def theme_css(tid):
    return (THEMES_DIR / tid / "theme.css").read_text(encoding="utf-8")


def theme_svg(tid, name):
    return (THEMES_DIR / tid / name).read_text(encoding="utf-8")


def all_skins_css():
    return "\n".join(theme_css(tid) for tid in ("opus", "starry", "tivano"))


def _parse_palette_tokens(tid):
    css = theme_css(tid)
    modes = {}
    for mode in ("light", "dark"):
        m = re.search(rf'html\[data-palette="{re.escape(tid)}"\]\[data-theme="{mode}"\] body\{{([^}}]+)\}}', css)
        if m:
            modes[mode] = {k: v.replace("!important", "").strip() for k, v in re.findall(r"--([\w-]+):([^;]+)", m.group(1))}
    return modes


import tower_app.features.web.core.ui_theme as ui_theme


def _tower_base_tokens():
    blocks = re.findall(r":root\{([^}]+)\}", ui_theme.TOKENS)[:2]
    colors = set(("bg card sunk side code codeh fg mute faint line acc acc-fg acc-soft "
                  "sel me peer run done old wait you ask oth idle gone waitbg yousoft youline "
                  "hotline add-bg add-fg del-bg del-fg add-em del-em hunk").split())
    base = {mode: {k: v for k, v in re.findall(r"--([\w-]+):([^;\n}]+)", blk) if k in colors}
            for mode, blk in zip(("light", "dark"), blocks)}
    for t in base.values():
        t.update({s + "-fg": "#fff" for s in ("you", "run", "old", "done")})
    return base


def palettes_fixture():
    pals = {tid: _parse_palette_tokens(tid) for tid in ("breeze", "aura", "aura-soft")}
    css = "\n".join(theme_css(tid) for tid in ("breeze", "aura", "aura-soft"))
    return _Box(PALETTES=pals, CSS=css, _BASE=_tower_base_tokens())


def opus_fixture():
    css = theme_css("opus")
    form_m = re.search(r'\{([^}]*--o-wash:[^}]+)\}', css)
    dark_m = re.search(r'html\[data-skin="opus"\]\[data-theme="dark"\]:not\(#o\) body\{([^}]+)\}', css)
    light_m = re.search(r'html\[data-skin="opus"\]\[data-theme="light"\]:not\(#o\) body\{([^}]+)\}', css)
    return _Box(
        SKIN='html[data-skin="opus"]',
        GATE='html[data-skin="opus"]:not(#o)',
        BG_OFF='html[data-skin="opus"][data-bg-off]:not(#o):not(#o2)',
        CSS=css,
        FORM=form_m.group(1) if form_m else "",
        DARK_MAT=dark_m.group(1) if dark_m else "",
        LIGHT_MAT=light_m.group(1) if light_m else "",
        NIGHT_URI="night.svg",
        DAWN_URI="dawn.svg",
        night_svg=lambda: theme_svg("opus", "night.svg"),
        dawn_svg=lambda: theme_svg("opus", "dawn.svg"),
        _split=split_selectors,
    )


def starry_fixture():
    css = theme_css("starry")
    # 从 theme.css 的根块与 body 块解析出 PALETTE 变量
    decls = {}
    for pat in (
        r'html\[data-skin="starry"\]\[data-theme="dark"\]:not\(#st\)\{([^}]+)\}',
        r'html\[data-skin="starry"\]\[data-theme="dark"\]:not\(#st\) body\{([^}]+)\}',
    ):
        for m in re.finditer(pat, css):
            decls.update(dict(re.findall(r"--([\w-]+):([^;]+)", m.group(1))))
    pal = {}
    for k, v in decls.items():
        val = v.replace("!important", "").strip()
        pal[k.replace("-", "_")] = val
        if k.startswith("st-"):
            pal[k[3:].replace("-", "_")] = val
    for key, sel_pat in (
        ("wash_nav", r"\.tn\{[^}]*background:(rgb\([^;!]+\))"),
        ("wash_side", r"\.wrap>\.side[^{]*\{[^}]*background:(rgb\([^;!]+\))"),
        ("wash_rail", r"\.rail\{[^}]*background:(rgb\([^;!]+\))"),
        ("wash_card", r"\.ledger-warn\{[^}]*background:(rgb\([^;!]+\))"),
        ("field", r"\.side input[^{]*\{[^}]*background:(rgb\([^;!]+\))"),
        ("chip", r"\.head \.pill[^{]*\{[^}]*background:(rgb\([^;!]+\))"),
    ):
        m = re.search(sel_pat, css)
        if m:
            pal[key] = m.group(1)
    pal.setdefault("wash_main", "rgb(5 8 20 / clamp(0,calc(.20 * var(--st-k)),1))")
    tok_m = re.search(r'\{([^}]*--st-k:[^}]+)\}', css)
    return _Box(
        SKIN='html[data-skin="starry"]',
        CSS=css,
        TOKENS=tok_m.group(1) if tok_m else "",
        PALETTE=pal,
        P=pal,
        SKY_URI="sky.svg",
        sky_svg=lambda: theme_svg("starry", "sky.svg"),
        _split=split_selectors,
    )


def tivano_fixture():
    css = theme_css("tivano")
    neutrals = {}
    for mode in ("light", "dark"):
        m = re.search(rf'html\[data-skin="tivano"\]\[data-theme="{mode}"\]:not\(#ti\) body\{{([^}}]+)\}}', css)
        if m:
            neutrals[mode] = {k: v.replace("!important", "").strip() for k, v in re.findall(r"--([\w-]+):([^;]+)", m.group(1)) if not k.startswith("ti-")}
    wall_colors = {}
    for mode in ("light", "dark"):
        svg = theme_svg("tivano", f"{mode}.svg")
        wall_colors[mode] = tuple(re.findall(r"fill='(#[0-9a-fA-F]{6})'", svg))
    materials = {
        "light": dict(chrome=(.67, .40), reading=(.67, .40), panel=(.67, .40)),
        "dark": dict(chrome=(.70, .42), reading=(.70, .42), panel=(.70, .42)),
    }
    return _Box(
        SKIN='html[data-skin="tivano"]',
        BG_OFF='html[data-skin="tivano"][data-bg-off]:not(#ti):not(#ti2)',
        LIGHT_URI="light.svg",
        DARK_URI="dark.svg",
        CSS=css,
        NEUTRALS=neutrals,
        WALL_COLORS=wall_colors,
        MATERIALS=materials,
        STATUS={"run": "", "done": "", "old": "", "you": "", "wait": ""},
        wallpaper=lambda mode: theme_svg("tivano", f"{mode}.svg"),
    )
