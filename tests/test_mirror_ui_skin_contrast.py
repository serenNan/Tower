"""纯 Python 合成 CSS 材质与 SVG 大面积底色；不启动浏览器。

孤立星点不作为文字底面；采样包含天空、星云、气辉、旋转银河和山脊。
"""
import math
from functools import lru_cache
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.core.mirror_ui_bgalpha as alpha
from tests import _theme_fixtures as theme_fx
palettes = theme_fx.palettes_fixture()
opus = theme_fx.opus_fixture()
starry = theme_fx.starry_fixture()
tivano = theme_fx.tivano_fixture()


def rgb(value):
    value = value.strip()
    if value.startswith('#'):
        value = value[1:]
        if len(value) == 3:
            value = ''.join(c * 2 for c in value)
        return tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return tuple(float(c) / 255 for c in re.search(r'rgb\((\d+) (\d+) (\d+)', value).groups())


def mix(front, back, amount):
    return tuple(a * amount + b * (1 - amount) for a, b in zip(front, back))


def contrast(a, b):
    def luminance(color):
        linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in color]
        return sum(c * weight for c, weight in zip(linear, (.2126, .7152, .0722)))
    lo, hi = sorted((luminance(a), luminance(b)))
    return (hi + .05) / (lo + .05)


def declarations(text):
    return dict(re.findall(r'--([\w-]+):([^;]+)', text))


def interpolate(stops, offset):
    for (left, c1, a1), (right, c2, a2) in zip(stops, stops[1:]):
        if offset <= right:
            fraction = max(0, (offset - left) / (right - left))
            return mix(c2, c1, fraction), a1 + (a2 - a1) * fraction
    return stops[-1][1:]


def ridge_offset(path, fill, x, y):
    if 'h1600' in path:
        return y / 1000
    coords = list(map(float, re.findall(r'[\d.]+', path.split('V')[0])))
    pairs = list(zip(coords[::2], coords[1::2]))
    for (x1, y1), (x2, y2) in zip(pairs, pairs[1:]):
        if x1 <= x <= x2:
            if y < y1 + (y2 - y1) * (x - x1) / (x2 - x1):
                return None
            break
    top = min(coords[1::2])
    return (y - top) / (1000 - top) if fill == 'url(#r)' else y / 1000


@lru_cache
def sky_samples(svg):
    """按 SVG 文档顺序做 source-over；只解释这两个皮肤使用的形状。"""
    root = ET.fromstring(svg)
    tag = lambda element: element.tag.rsplit('}', 1)[-1]
    gradients = {}
    for element in root.iter():
        if tag(element) in ('linearGradient', 'radialGradient'):
            gradients[element.get('id')] = (tag(element), [
                (float(stop.get('offset', '0')), rgb(stop.get('stop-color')),
                 float(stop.get('stop-opacity', '1'))) for stop in element])

    def paint(element, point, background):
        name = tag(element)
        if name in ('defs', 'circle'):
            return background
        x, y = point
        if name in ('svg', 'g'):
            transform = element.get('transform')
            if transform:
                degrees, cx, cy = map(float, re.findall(r'-?[\d.]+', transform))
                angle = -math.radians(degrees)
                dx, dy = x - cx, y - cy
                x, y = cx + dx * math.cos(angle) - dy * math.sin(angle), cy + dx * math.sin(angle) + dy * math.cos(angle)
            for child in element:
                background = paint(child, (x, y), background)
            return background
        fill = element.get('fill')
        if not fill:
            return background
        offset = y / 1000
        if name == 'ellipse':
            cx, cy, rx, ry = (float(element.get(key)) for key in ('cx', 'cy', 'rx', 'ry'))
            offset = math.hypot((x - cx) / rx, (y - cy) / ry)
            if offset > 1:
                return background
        elif name == 'path':
            offset = ridge_offset(element.get('d'), fill, x, y)
            if offset is None:
                return background
        else:
            raise AssertionError(name)
        if fill.startswith('url('):
            _, stops = gradients[fill[5:-1]]
            color, opacity = interpolate(stops, offset)
        else:
            color, opacity = rgb(fill), 1
        return mix(color, background, opacity * float(element.get('opacity', '1')))

    return [paint(root, (x, y), (0, 0, 0))
            for y in range(0, 1001, 20) for x in range(0, 1601, 20)]


def minimum_k(css, token):
    formula = declarations(css)[token]
    base, factor = re.search(r'calc\(([.\d]+) \+ ([.\d]+) \*', formula).groups()
    return float(base) + float(factor) * min(1, alpha.MIN / 90)


@lru_cache
def tool_style(module):
    """取皮肤工具目标的最终 color/opacity，缺失覆盖时用共享会话样式。"""
    import tower_app.features.web.chat.mirror_sessions_ui as mirror_sessions_ui
    css = mirror_sessions_ui.CSS + module.CSS
    color, opacity = 'var(--faint)', 1
    for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
        if '.tsum .to' not in selector:
            continue
        for key, value in re.findall(r'(?<![\w-])(color|opacity):([^;{}]+)', body):
            value = value.replace('!important', '').strip()
            if key == 'color':
                color = value
            else:
                opacity = float(value)
    match = re.fullmatch(r'var\(--([\w-]+)\)', color)
    if not match:
        match = re.fullmatch(r'color-mix\(in srgb,var\(--([\w-]+)\) ([\d.]+)%,transparent\)', color)
        if not match:
            raise AssertionError(color)
        opacity *= float(match[2]) / 100
    return match[1], opacity


def tool_color(module, tokens, background):
    token, opacity = tool_style(module)
    return mix(tokens[token], background, opacity)


def case_contrasts(skin, mode, palette):
    module = opus if skin == 'opus' else starry
    import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
    cc_blocks = re.findall(r':root\{([^}]+)\}', mirror_ui_cc.CSS)
    base = declarations(cc_blocks[mode == 'dark']) if palette == 'default' else palettes.PALETTES[palette][mode]
    tokens = {key: rgb(base[key]) for key in ('fg', 'mute', 'faint', 'bg', 'side', 'card', 'code')}
    if skin == 'opus':
        material = opus.DARK_MAT if mode == 'dark' else opus.LIGHT_MAT
        originals = dict(tokens)
        faint_ratio = float(re.search(r'--o-mute0\) ([\d.]+)%', material)[1]) / 100
        tokens['faint'] = mix(tokens['mute'], tokens['faint'], faint_ratio)
        k = minimum_k(opus.FORM, 'o-wash')
        skies = sky_samples(opus.night_svg() if mode == 'dark' else opus.dawn_svg())
        layers = [(None, 0)]
        for name in ('chrome', 'raised', 'raised-2', 'code'):
            token, percent = re.search(r'--o-' + name + r':color-mix\(in srgb,var\(--(\w+)\) clamp\(0%,calc\(([\d.]+)%', material).groups()
            layers.append((originals[token], float(percent) / 100 * k))
    else:
        originals = dict(tokens)
        if palette == 'default':
            tokens.update({key: rgb(starry.P[key]) for key in ('fg', 'mute', 'faint')})
        faint_ratio = float(re.search(r'--st-mute0\) ([\d.]+)%', starry.CSS)[1]) / 100
        tokens['faint'] = mix(originals['mute'], originals['faint'], faint_ratio)
        k = minimum_k(starry.TOKENS, 'st-k')
        skies = sky_samples(starry.sky_svg())
        layers = [(None, 0)]
        for name in ('wash_nav', 'wash_side', 'wash_rail', 'wash_card', 'chip', 'code', 'me'):
            value = starry.P[name]
            amount = float(re.search(r'calc\(([\d.]+) \*', value)[1]) * k
            layers.append((rgb(value), amount))
    minima = {name: float('inf') for name in ('fg', 'mute', 'faint', 'tool')}
    for sky in skies:
        for color, amount in layers:
            background = mix(color, sky, amount) if color else sky
            for name in minima:
                foreground = tool_color(module, tokens, background) if name == 'tool' else tokens[name]
                minima[name] = min(minima[name], contrast(foreground, background))
    return minima


def tivano_contrasts(mode, palette, setting):
    """实际生成的中性 token、原创路径、滑块下限及20%状态文字声明。"""
    tokens = {key: rgb(value) for key, value in tivano.NEUTRALS[mode].items()}
    import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
    base = declarations(re.findall(r':root\{([^}]+)\}', mirror_ui_cc.CSS)[mode == 'dark']) if palette == 'default' else palettes.PALETTES[palette][mode]
    status = {name: rgb(base[name]) for name in tivano.STATUS}
    k = .35 + 1.3 * min(1, setting / 90)
    skies = [tokens['bg']] if setting == alpha.OFF else set(sky_samples(tivano.wallpaper(mode)))
    surface = rgb('#ffffff' if mode == 'light' else '#1e1e20')
    layers = [(surface, max(floor, min(1, amount * k)))
                             for amount, floor in tivano.MATERIALS[mode].values()]
    # 代码块和首页标题的叠色也算作文字底；纯色弹层/无透明度降级一并覆盖。
    backgrounds = [tokens[key] for key in ('bg', 'side', 'card', 'code')]
    for sky in skies:
        for color, amount in layers:
            background = mix(color, sky, amount) if color else sky
            backgrounds.extend((background, mix(tokens['fg'], background, .05)))
            backgrounds.extend(mix(color, background, .06) for color in status.values())
    foregrounds = {key: tokens[key] for key in ('fg', 'mute', 'faint')}
    foregrounds['tool'] = tokens['mute']
    status_mix = float(re.search(r'color:color-mix\(in srgb,var\(--run\) ([\d.]+)%,var\(--fg\)\)', tivano.CSS)[1]) / 100
    foregrounds.update({name: mix(color, tokens['fg'], status_mix) for name, color in status.items()})
    return {name: min(contrast(color, background) for background in backgrounds)
            for name, color in foregrounds.items()}


class SkinContrastTest(unittest.TestCase):
    def test_wcag_reference_and_source_over(self):
        self.assertEqual(contrast(rgb("#000"), rgb("#fff")), 21)
        self.assertEqual(mix(rgb("#fff"), rgb("#000"), .25), (.25, .25, .25))

    def test_tivano_text_and_status_contrast(self):
        for mode in ('light', 'dark'):
            for palette in ('aura', 'default', 'breeze', 'aura-soft'):
                for setting in (alpha.MIN, alpha.DEFAULT, 90, alpha.OFF):
                    values = tivano_contrasts(mode, palette, setting)
                    for name, value in values.items():
                        with self.subTest(mode=mode, palette=palette, setting=setting, text=name):
                            self.assertGreaterEqual(value, 4.5, values)

    def test_minimum_transparency_contrast(self):
        for skin, mode in (('opus', 'dark'), ('opus', 'light'), ('starry', 'dark')):
            for palette in ('aura', 'default'):
                values = case_contrasts(skin, mode, palette)
                for name, value in values.items():
                    with self.subTest(skin=skin, mode=mode, palette=palette, text=name):
                        self.assertGreaterEqual(value, 7 if name == 'fg' else 4.5, values)


if __name__ == '__main__':
    unittest.main()
