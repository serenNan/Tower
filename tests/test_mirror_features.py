"""mirror_features：开关文件格式、默认全开、损坏容错、mtime 缓存与节流。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_features as features


class TestFeatures(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.tmp / "features.json"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_FEATURES_FILE": str(self.file)}))
        features.reset()
        self.addCleanup(features.reset)

    def write(self, text):
        self.file.write_text(text, encoding="utf-8")
        features.reset()

    def test_无文件全开(self):
        self.assertEqual(features.disabled(), features.MISSING)
        self.assertTrue(all(features.enabled(n) for n in ("issues", "company", "quota")))

    def test_只关issues_其余照开(self):
        self.write('{"issues": false}')
        self.assertFalse(features.enabled("issues"))
        self.assertTrue(features.enabled("company"))
        self.assertTrue(features.enabled("quota"))

    def test_只有字面量false才关(self):
        self.write(json.dumps({"issues": 0, "company": None, "quota": "false", "x": True, "y": ""}))
        self.assertEqual(features.disabled(), features.MISSING)

    def test_损坏或形状不对按全开且不抛(self):
        for text in ("", "{", "[1, 2]", "null", '"x"', '{"issues": false'):
            with self.subTest(text=text):
                self.write(text)
                self.assertEqual(features.disabled(), features.MISSING)
        self.file.write_bytes(b"\xff\xfe\x00")
        features.reset()
        self.assertEqual(features.disabled(), features.MISSING)

    def test_目录而非文件也按全开(self):
        self.file.mkdir()
        features.reset()
        self.assertEqual(features.disabled(), features.MISSING)

    def test_签名不变不重复解析_变了才重读(self):
        self.write('{"issues": false}')
        with mock.patch.object(features, "_parse", wraps=features._parse) as parse, \
                mock.patch.object(features, "_now", side_effect=[100.0, 102.0, 104.0]):
            features.reset()
            features.disabled(); features.disabled()      # 两次都过了 TTL，要 stat，但签名没变
            self.assertEqual(parse.call_count, 1)         # reset 后第一次读盘解析
            self.file.write_text('{"quota": false}', encoding="utf-8")
            os.utime(self.file, ns=(1, 1))
            self.assertEqual(features.disabled(), features.MISSING | {"quota"})
            self.assertEqual(parse.call_count, 2)

    def test_ttl内不stat(self):
        self.write('{"issues": false}')
        features.disabled()
        with mock.patch.object(Path, "stat", side_effect=AssertionError("TTL 内不该 stat")):
            for _ in range(100):
                self.assertFalse(features.enabled("issues"))

    def test_文件被删后恢复全开(self):
        self.write('{"issues": false}')
        self.assertFalse(features.enabled("issues"))
        self.file.unlink()
        features.reset()
        self.assertTrue(features.enabled("issues"))

    def test_默认路径在主仓库_local下且不含worktrees(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("TOWER_FEATURES_FILE")
            p = str(features.path())
        self.assertTrue(p.endswith("/.local/features.json"))
        self.assertNotIn("/.claude/worktrees/", p)


if __name__ == "__main__":
    unittest.main()
