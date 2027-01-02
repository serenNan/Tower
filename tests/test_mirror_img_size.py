"""历史截图先留好位置：宽高从图片开头量出来写进缩略图，量不出就退回老样子。"""
import base64
import io
import re
import struct
import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "skills/central-hub/scripts")]

import tower_app.features.web.chat.mirror_bubbles as mirror_bubbles
from tower_app.features.sessions.launch import mirror_filecard
from tower_app.features.web.chat import mirror_chat_img, mirror_ui_kit
from tower_app.features.web.chat import mirror_img_size as sizes
from tests import feature_file


def png(w, h):
    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + part(b"IDAT", zlib.compress(b"".join(b"\0" + b"\x80" * w * 3 for _ in range(h)))) + part(b"IEND", b""))


def exif(turn, order="<"):
    mark = b"II*\0" if order == "<" else b"MM\0*"
    tiff = mark + struct.pack(order + "I", 8) + struct.pack(order + "H", 1) + struct.pack(order + "HHIHH", 0x0112, 3, 1, turn, 0)
    body = b"Exif\0\0" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


def jpeg(w, h, before=b"", sof=0xC0):
    return (b"\xff\xd8" + before + b"\xff\xc4\x00\x04\0\0" + bytes([0xFF, sof]) + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\1\x11\0"
            + b"\xff\xd9")


def webp(kind, body):
    return b"RIFF" + struct.pack("<I", len(body) + 12) + b"WEBP" + kind + struct.pack("<I", len(body)) + body


class SizeTests(unittest.TestCase):
    def test_each_format(self):
        cases = {"png": png(640, 480), "gif": b"GIF89a" + struct.pack("<HH", 640, 480) + b"\0" * 20,
                 "jpeg": jpeg(640, 480), "渐进式 jpeg": jpeg(640, 480, sof=0xC2),
                 "webp 有损": webp(b"VP8 ", b"\0\0\0\x9d\x01\x2a" + struct.pack("<HH", 640, 480)),
                 "webp 无损": webp(b"VP8L", b"\x2f" + struct.pack("<I", 639 | 479 << 14) + b"\0" * 8),
                 "webp 扩展": webp(b"VP8X", b"\0" * 4 + (639).to_bytes(3, "little") + (479).to_bytes(3, "little"))}
        for name, data in cases.items():
            with self.subTest(name):
                self.assertEqual(sizes.size(data), (640, 480))

    def test_phone_portrait_photo_is_turned(self):
        for order in "<>":
            for turn, want in ((1, (640, 480)), (3, (640, 480)), (6, (480, 640)), (8, (480, 640))):
                with self.subTest(order=order, turn=turn):
                    self.assertEqual(sizes.size(jpeg(640, 480, exif(turn, order))), want)

    def test_broken_or_unknown_gives_nothing(self):
        for name, data in {"空": b"", "文字": b"hello", "半截 png": png(9, 9)[:18], "假 png": b"\x89PNG\r\n\x1a\n" + b"0" * 32, "半截 jpeg": jpeg(9, 9)[:9], "半截 webp": webp(b"VP8X", b"")[:20],
                           "宽为零": b"GIF89a" + struct.pack("<HH", 0, 480), "jpeg 段长为零": b"\xff\xd8\xff\xe0\0\0" + b"\0" * 50,
                           "方向信息残缺": jpeg(9, 9, b"\xff\xe1\x00\x0aExif\0\0")[:14]}.items():
            with self.subTest(name):
                self.assertIsNone(sizes.size(data))
        self.assertEqual(sizes.size(jpeg(9, 7, b"\xff\xe1\x00\x0aExif\0\0II")), (9, 7))

    def test_reads_only_the_head_and_goes_deeper_for_jpeg(self):
        asked = []
        far = jpeg(640, 480, b"\xff\xe2" + struct.pack(">H", 60002) + b"\0" * 60000)
        for data, want in ((png(300, 200) + b"x" * 9000, [sizes.HEAD]), (far, [sizes.HEAD, sizes.DEEP])):
            asked.clear()
            self.assertIn("--iw:", sizes._style(lambda n: asked.append(n) or data[:n]))
            self.assertEqual(asked, want)
        self.assertIn("--iw:640;--ih:480", sizes.style_b64(base64.b64encode(far).decode()))
        self.assertIn("--iw:640;--ih:480", sizes.style_stream(io.BytesIO(far)))

    def test_padding_between_parts_is_skipped_at_once(self):
        self.assertEqual(sizes.size(jpeg(640, 480, b"\xff" * 5000)), (640, 480))
        self.assertIsNone(sizes.size(b"\xff\xd8" + b"\xff" * sizes.DEEP))

    def test_bad_base64_is_ignored(self):
        self.assertEqual(sizes.style_b64("A"), "")
        self.assertEqual(sizes.style_b64("图片"), "")


class PlaceTests(unittest.TestCase):
    def test_chat_shots_carry_their_own_size(self):
        shots = [("image/png", base64.b64encode(png(300, 200)).decode()), ("image/png", "AAAA"), ("image/png", base64.b64encode(png(50, 90)).decode())]
        rows = [("me", "", "看图", "2026-12-23T10:00:00Z", shots), ("peer", "别的会话", "看图", "2026-12-23T10:00:01Z", shots, "w1:p1")]
        for bid, html in mirror_bubbles._bubbles(rows, {"id": "w1:p9", "status": "空闲"}):
            imgs = re.findall(r"<img[^>]*>", html)
            self.assertEqual([re.findall(r"--iw:(\d+);--ih:(\d+)", i) for i in imgs], [[("300", "200")], [], [("50", "90")]])
            self.assertIn(f'src="/s/w1%3Ap9/img/{bid}/2?s=1" alt="截图"', imgs[2])

    def test_no_rule_resets_the_reserved_width(self):
        """后写的样式再出现 width:auto 或写死 max-height，留的位置就跟成品对不上。"""
        import tower_app.features.web.chat.mirror_ui_a as mirror_ui_a
        steward = feature_file.plugin("steward", "mirror_steward_chat")
        for name, css in {"文件卡": mirror_filecard.CSS, "路径图": mirror_chat_img.CSS, **({"管家页": steward.CSS + steward.MAIN_CSS} if steward else {}),
                          "终端皮肤": mirror_ui_a.CSS, "公共件": mirror_ui_kit.KIT_CSS}.items():
            rules = re.findall(r"[^{}]*(?:\.shot|\.sf-photo)[^{}]* img\{([^}]*)\}", css)
            self.assertTrue(rules, name)
            for rule in rules:
                self.assertIn("--mh:", rule, name)
                self.assertNotRegex(rule, r"(?<![-\w])width:auto|max-height:\d")


if __name__ == "__main__":
    unittest.main()
