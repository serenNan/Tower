"""把 Lucide 图标包（解开的 lucide-static）收成一个「名字 -> 单条线条路径」的表。
升级图标库时跑：python3 tools/lucide_icons.py <解开的 package 文件夹>"""
import json
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_NUM = r"(-?(?:\d+\.?\d*|\.\d+))"
_START = re.compile(rf"[Mm]\s*{_NUM}[ ,]*{_NUM}(.*)", re.S)
OUT = Path(__file__).resolve().parents[1] / "tower_app/features/web/core/icons"


def _n(value):
    return f"{value:.4f}".rstrip("0").rstrip(".") or "0"


def _ellipse(cx, cy, rx, ry):
    return f"M{_n(cx - rx)} {_n(cy)}a{_n(rx)} {_n(ry)} 0 1 0 {_n(2 * rx)} 0a{_n(rx)} {_n(ry)} 0 1 0 {_n(-2 * rx)} 0"


def _rect(x, y, w, h, rx, ry):
    if not rx:
        return f"M{_n(x)} {_n(y)}h{_n(w)}v{_n(h)}h{_n(-w)}z"
    arc = lambda dx, dy: f"a{_n(rx)} {_n(ry)} 0 0 1 {_n(dx)} {_n(dy)}"
    return (f"M{_n(x + rx)} {_n(y)}h{_n(w - 2 * rx)}{arc(rx, ry)}v{_n(h - 2 * ry)}{arc(-rx, ry)}"
            f"h{_n(2 * rx - w)}{arc(-rx, -ry)}v{_n(2 * ry - h)}{arc(rx, -ry)}z")


def shape(node):
    kind = node.tag.split("}")[-1]
    num = lambda key, default=0.0: float(node.get(key, default))
    if kind == "path":
        x, y, rest = _START.match(node.get("d").strip()).groups()  # 开头改成绝对移动，才能接在别的线条后面
        more = ("l" if node.get("d").strip()[0] == "m" else "L") if re.match(r"[ ,]*[-.\d]", rest) else ""  # 后面直接跟着坐标的是连线
        return f"M{x} {y}{more}{rest.lstrip(' ,')}"
    if kind == "circle":
        return _ellipse(num("cx"), num("cy"), num("r"), num("r"))
    if kind == "ellipse":
        return _ellipse(num("cx"), num("cy"), num("rx"), num("ry"))
    if kind == "line":
        return f"M{node.get('x1')} {node.get('y1')}L{node.get('x2')} {node.get('y2')}"
    if kind == "polyline":
        return "M" + "L".join(" ".join(pair) for pair in re.findall(r"([\d.-]+)[ ,]+([\d.-]+)", node.get("points")))
    if kind == "rect":
        rx = num("rx", node.get("ry", 0))
        return _rect(num("x"), num("y"), num("width"), num("height"), rx, num("ry", rx))
    raise SystemExit(f"不认识的图形：{kind}")


def main(package):
    package = Path(package)
    table = {one.stem: "".join(map(shape, ET.parse(one).getroot())) for one in sorted((package / "icons").glob("*.svg"))}
    OUT.mkdir(exist_ok=True)
    (OUT / "lucide.json").write_text("{\n" + ",\n".join(f"{json.dumps(k)}:{json.dumps(v)}" for k, v in table.items()) + "\n}\n", encoding="utf-8")
    shutil.copy(package / "LICENSE", OUT / "LUCIDE-LICENSE.txt")
    print(len(table), "个图标")


if __name__ == "__main__":
    main(sys.argv[1])
