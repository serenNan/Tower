"""test_small_img.py — 缩略图：该压的压小、不该压的给原图、方向和透明不走样。"""
import io, os, shutil, tempfile, unittest
from pathlib import Path
from unittest import mock

from tower_app.features.web.chat import mirror_chat_img, mirror_img_size
from tower_app.features.web.core import small_img

try:
    from PIL import Image
except ImportError:
    Image = None


def pic(size, kind="PNG", mode="RGB", **more):
    out = io.BytesIO()
    Image.effect_noise(size, 60).convert(mode).save(out, kind, **more)
    return out.getvalue()


def look(got):
    return Image.open(io.BytesIO(got[0]))


@unittest.skipUnless(Image and shutil.which("sips"), "要 Pillow 和 macOS 的 sips")
class SmallImgTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        p = mock.patch.dict(os.environ, {"TOWER_SMALL_IMG_DIR": str(self.tmp / "small"), "TOWER_SMALL_IMG_LOG": str(self.tmp / "small.log")})
        p.start()
        self.addCleanup(p.stop)

    def test_big_picture_shrinks_and_is_made_once(self):
        got = small_img.of_bytes(pic((2880, 1800)), "s1", 0)
        self.assertEqual((look(got).size, got[1]), ((720, 450), "image/jpeg"))
        with mock.patch.object(small_img.subprocess, "run", side_effect=AssertionError("又压了一遍")):
            self.assertEqual(small_img.kept("s1", 0), got)
        self.assertIsNone(small_img.kept("s2", 0))

    def test_long_page_stays_readable(self):
        self.assertEqual(look(small_img.of_bytes(pic((1200, 9000)), "long")).size, (360, 2700))

    def test_see_through_stays_see_through(self):
        got = small_img.of_bytes(pic((1600, 1000), mode="RGBA"), "alpha")
        self.assertEqual((got[1], look(got).mode), ("image/png", "RGBA"))
        self.assertEqual(small_img.of_bytes(pic((1600, 1000), transparency=(1, 2, 3)), "one colour")[1], "image/png")  # 只标一种颜色透明

    def test_phone_photo_stands_the_same_way(self):
        """手机竖拍：像素是横的，靠方向标记转正。压完量出来的宽高还得是竖的。"""
        exif = Image.Exif()
        exif[0x0112] = 6
        raw = pic((4000, 3000), "JPEG", exif=exif)
        got = small_img.of_bytes(raw, "phone")
        (w, h), (W, H) = mirror_img_size.size(raw), mirror_img_size.size(got[0])
        self.assertAlmostEqual(W / H, w / h, places=2)
        self.assertLess(W, H)

    def test_moving_small_and_broken_pictures_keep_the_original(self):
        frames = [Image.new("RGB", (1600, 900), c) for c in ("red", "blue")]
        for name, kind in (("gif", "GIF"), ("webp", "WEBP"), ("apng", "PNG")):
            out = io.BytesIO()
            frames[0].save(out, kind, save_all=True, append_images=frames[1:], duration=100)
            self.assertIsNone(small_img.of_bytes(out.getvalue(), name), name)
        self.assertIsNone(small_img.of_bytes(pic((600, 400)), "little"))
        self.assertIsNone(small_img.of_bytes(b"not a picture", "bad"))
        self.assertTrue(small_img.of_bytes(pic((2880, 1800))[:33] + b"junk" * 99, "junk") is None)  # 头是好的，里面是坏的
        self.assertIn("没压成", (self.tmp / "small.log").read_text(encoding="utf-8"))

    def test_local_file_gives_small_only_when_asked_and_follows_edits(self):
        real = self.tmp / "a.png"
        real.write_bytes(pic((2000, 1000)))
        with mock.patch.object(mirror_chat_img, "locate", lambda path: str(real)):
            self.assertEqual(mirror_chat_img.get("/i/x/a.png")[1], real.read_bytes())
            self.assertEqual(look(mirror_chat_img.get("/i/x/a.png", True)[1:]).size, (720, 360))
            real.write_bytes(pic((1000, 2000)))
            self.assertEqual(look(mirror_chat_img.get("/i/x/a.png", True)[1:]).size, (720, 1440))

    def test_old_ones_are_dropped(self):
        with mock.patch.object(small_img, "KEEP", 2), mock.patch.object(small_img, "TIDY_EVERY", 1), mock.patch.object(small_img, "_made", 0):
            for n in range(5):
                small_img.of_bytes(pic((1500, 900)), "n", n)
                os.utime(small_img.folder() / (small_img._name("chat", "n", n) + ".jpg"), (n, n))
            small_img._tidy()
            self.assertEqual([bool(small_img.kept("n", n)) for n in range(5)], [False] * 3 + [True] * 2)

    def test_wanted(self):
        self.assertTrue(small_img.wanted("a=2&s=1"))
        self.assertFalse(small_img.wanted("s=12"))


if __name__ == "__main__":
    unittest.main()
