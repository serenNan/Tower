"""ios_signing.py 单测：用假签名文件，不碰本机 Xcode 的签名目录。"""
import os
import plistlib
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tower_plugins.ios_build import ios_signing as signing

DAY = 86400
APP = "TEAM.com.x.tower"


def profile(path, ident, expires):
    """造一份签名文件：真文件是一层二进制外壳裹着明文 plist，这里照样裹上。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = plistlib.dumps({"Entitlements": {"application-identifier": ident},
                           "ExpirationDate": datetime.fromtimestamp(expires, timezone.utc).replace(tzinfo=None)})
    path.write_bytes(b"0\x82\x30\xff\x00junk" + body + b"\x00\xa0\x82tail")
    return path


class T(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()
        env = mock.patch.dict(os.environ, {"TOWER_IOS_PROFILES": str(self.cache)})
        env.start()
        self.addCleanup(env.stop)
        self.now = float(int(time.time()))
        self.away = self.root / "aside"

    def names(self):
        return sorted(p.name for p in self.cache.iterdir())

    def test_read_real_shape_and_garbage(self):
        good = profile(self.root / "a.mobileprovision", APP, self.now + DAY)
        self.assertEqual(signing.read(good), (APP, self.now + DAY))
        for raw in (b"", b"no plist here", b"<?xml version='1.0'?><plist><dict></plist>", b"<?xml?><plist><dict/></plist>"):
            bad = self.root / "bad.mobileprovision"
            bad.write_bytes(raw)
            self.assertIsNone(signing.read(bad), raw)
        self.assertIsNone(signing.read(self.root / "missing"))

    def test_app_expiry_is_the_earliest_of_app_and_extensions(self):
        app = self.root / "T.app"
        self.assertIsNone(signing.app_expiry(app))
        profile(app / "embedded.mobileprovision", APP, self.now + 7 * DAY)
        profile(app / "PlugIns" / "W.appex" / "embedded.mobileprovision", APP + ".widget", self.now + 2 * DAY)
        self.assertEqual(signing.app_expiry(app), self.now + 2 * DAY)
        (app / "PlugIns" / "W.appex" / "embedded.mobileprovision").write_bytes(b"broken")
        self.assertIsNone(signing.app_expiry(app))   # 有一份读不出就不能说「没问题」

    def test_set_aside_takes_only_our_old_ones(self):
        profile(self.cache / "old.mobileprovision", APP, self.now + 2 * DAY)
        profile(self.cache / "old-widget.mobileprovision", APP + ".widget", self.now - DAY)
        profile(self.cache / "new-share.mobileprovision", APP + ".share", self.now + 6.9 * DAY)
        profile(self.cache / "other.mobileprovision", "TEAM.com.x.pomodoro", self.now + DAY)
        profile(self.cache / "lookalike.mobileprovision", APP + "2", self.now + DAY)
        (self.cache / "broken.mobileprovision").write_bytes(b"?")
        self.assertEqual(signing.set_aside(APP, self.now + 6 * DAY, self.away), 2)
        self.assertEqual(self.names(), ["broken.mobileprovision", "lookalike.mobileprovision", "new-share.mobileprovision", "other.mobileprovision"])
        self.assertEqual(sorted(signing.put_back(self.away)), [APP, APP + ".widget"])   # 苹果没发新的：原样放回
        self.assertEqual(len(self.names()), 6)
        self.assertEqual(signing.read(self.cache / "old.mobileprovision"), (APP, self.now + 2 * DAY))

    def test_put_back_drops_only_the_renewed(self):
        profile(self.cache / "old.mobileprovision", APP, self.now + 2 * DAY)
        profile(self.cache / "old-widget.mobileprovision", APP + ".widget", self.now + 2 * DAY)
        signing.set_aside(APP, self.now + 6 * DAY, self.away)
        profile(self.cache / "fresh.mobileprovision", APP, self.now + 7 * DAY)
        self.assertEqual(signing.put_back(self.away), [APP + ".widget"])
        self.assertEqual(self.names(), ["fresh.mobileprovision", "old-widget.mobileprovision"])

    def test_same_file_back_from_apple_is_not_a_renewal(self):
        profile(self.cache / "old.mobileprovision", APP, self.now + 2 * DAY)
        signing.set_aside(APP, self.now + 6 * DAY, self.away)
        profile(self.cache / "old.mobileprovision", APP, self.now + 2 * DAY)
        self.assertEqual(signing.put_back(self.away), [APP])
        self.assertEqual(self.names(), ["old.mobileprovision"])

    def test_killed_halfway_is_recovered_next_time(self):
        """编到一半被杀掉，没人放回：下次开跑先找回来，再照常挪开。"""
        profile(self.cache / "old.mobileprovision", APP, self.now + 2 * DAY)
        profile(self.cache / "old-widget.mobileprovision", APP + ".widget", self.now + 2 * DAY)
        signing.set_aside(APP, self.now + 6 * DAY, self.away)
        profile(self.cache / "fresh.mobileprovision", APP, self.now + 7 * DAY)   # 被杀前主程序那份已经换到
        (self.away / "half.mobileprovision").write_bytes(b"?")   # 搬到一半的坏文件不能让以后每次都崩
        self.assertEqual(signing.set_aside(APP, self.now + 6 * DAY, self.away), 1)
        self.assertEqual(signing.put_back(self.away), [APP + ".widget"])
        self.assertEqual(self.names(), ["fresh.mobileprovision", "old-widget.mobileprovision"])
        self.assertEqual(list(self.away.iterdir()), [])

    def test_no_cache_dir(self):
        with mock.patch.dict(os.environ, {"TOWER_IOS_PROFILES": str(self.root / "nope")}):
            self.assertEqual(signing.set_aside(APP, self.now, self.away), 0)
            self.assertEqual(signing.put_back(self.away), [])


if __name__ == "__main__":
    unittest.main()
