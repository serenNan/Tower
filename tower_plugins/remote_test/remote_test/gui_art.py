"""分担窗口的图形：纯标准库画抗锯齿圆角块，输出 PNG 给 tkinter 用（画布自带的圆角有锯齿）。"""
import struct
import zlib


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _mix(under, over, amount):
    return tuple(round(a + (b - a) * amount) for a, b in zip(under, over))


def _cover(x, y, box, radius):
    """像素中心落在圆角矩形里的程度（0–1），边缘按距离过渡。"""
    left, top, right, bottom = box
    dx = max(left + radius - x, x - (right - radius), 0)
    dy = max(top + radius - y, y - (bottom - radius), 0)
    if dx and dy:
        inside = radius - (dx * dx + dy * dy) ** .5
    else:
        inside = min(x - left, right - x, y - top, bottom - y)
    return max(0.0, min(1.0, inside + .5))


def _png(width, height, rows):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b''.join(b'\0' + row for row in rows))) + chunk(b'IEND', b''))


def _band(y, box, radius):
    """这一行相对圆角块的位置；外面和中段每行都一样，归成同一个键。"""
    top, bottom, edge = box[1], box[3], max(radius, 1)
    if y < top - 1 or y > bottom + 1:
        return 'out'
    return 'mid' if top + edge <= y <= bottom - edge else y


def block(width, height, under, shapes):
    """在 under 底色上依次叠圆角块；shapes 每项 (左上右下, 圆角半径, 颜色)。相同的行只算一次。"""
    layers = [(box, min(radius, (box[2] - box[0]) / 2, (box[3] - box[1]) / 2), rgb(color)) for box, radius, color in shapes]
    cache, rows = {}, []
    for y in range(height):
        key = tuple(_band(y + .5, box, radius) for box, radius, _ in layers)
        if key not in cache:
            line = bytearray()
            for x in range(width):
                color = rgb(under)
                for box, radius, over in layers:
                    color = _mix(color, over, _cover(x + .5, y + .5, box, radius))
                line += bytes(color)
            cache[key] = bytes(line)
        rows.append(cache[key])
    return _png(width, height, rows)


def card(width, height, radius, fill, line, under):
    return block(width, height, under, [((0, 0, width, height), radius, line),
                                        ((1, 1, width - 1, height - 1), radius - 1, fill)])


def switch(width, height, on, track, knob, under):
    gap = max(2, round(height * .11))
    size = height - gap * 2
    left = width - gap - size if on else gap
    return block(width, height, under, [((0, 0, width, height), height / 2, track),
                                        ((left, gap, left + size, gap + size), size / 2, knob)])


def bar(width, height, ratio, fill, track, under):
    """占用条：有占用时至少画出一个圆头。"""
    shapes = [((0, 0, width, height), height / 2, track)]
    if ratio > 0:
        shapes.append(((0, 0, max(height, width * min(ratio, 1)), height), height / 2, fill))
    return block(width, height, under, shapes)
