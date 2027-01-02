"""会话内 AI 创建的定时任务提取：CronCreate/CronDelete 重放、过期过滤、中文周期与首屏载体。"""
import html
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import tower_app.features.web.chat.mirror_crons as crons


def _use(tid, name, inp, ts="2026-12-15T10:00:00Z"):
    return json.dumps({"type": "assistant", "timestamp": ts,
                       "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}},
                      ensure_ascii=False)


def _res(tid, text, tur=None, is_error=False, ts="2026-12-15T10:00:01Z"):
    o = {"type": "user", "timestamp": ts,
         "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": is_error}]}}
    if tur is not None:
        o["toolUseResult"] = tur
    return json.dumps(o, ensure_ascii=False)


class MirrorCrons(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        crons._CACHE.clear()

    def _write(self, lines, name="s.jsonl"):
        p = self.tmp / name
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return p

    def test_cn_schedule_formats_common_crons_in_chinese(self):
        self.assertEqual(crons.cn_schedule("42 22 * * 1-5", "Weekdays at 10:42 PM", True), "工作日 22:42")
        self.assertEqual(crons.cn_schedule("3 22 * * *", "Every day at 10:03 PM", True), "每天 22:03")
        self.assertEqual(crons.cn_schedule("0 18 6 12 *", "", False), "12-06 18:00（一次）")
        self.assertEqual(crons.cn_schedule("*/15 * * * *", "", True), "每 15 分钟")
        self.assertEqual(crons.cn_schedule("0 */2 * * *", "", True), "每 2 小时")
        self.assertEqual(crons.cn_schedule("weird", "Custom", True), "Custom")

    def test_replays_create_delete_and_filters_expired_oneshot(self):
        now = 1797400000  # 秒
        p = self._write([
            "{ 坏 json 行跳过",
            _use("u1", "CronCreate", {"cron": "3 22 * * *", "prompt": "写今日日报：按模板汇总"}),
            _res("u1", "Scheduled recurring job a1b2c3d4 (Every day at 10:03 PM).",
                 {"id": "a1b2c3d4", "humanSchedule": "Every day at 10:03 PM", "recurring": True, "nextFireAt": (now + 3600) * 1000}),
            _use("u2", "CronCreate", {"cron": "42 22 * * 1-5", "prompt": "写今天的日报（工作日）：窗口 22:30"}),
            _res("u2", "Scheduled recurring job b1da7465 (Weekdays at 10:42 PM).",
                 {"id": "b1da7465", "humanSchedule": "Weekdays at 10:42 PM", "recurring": True, "nextFireAt": (now + 7200) * 1000}),
            _use("u3", "CronDelete", {"id": "a1b2c3d4"}),
            _res("u3", "Cancelled job a1b2c3d4.", {"id": "a1b2c3d4"}),
            # 已过期的一次性任务 -> 过滤掉
            _use("u4", "CronCreate", {"cron": "0 18 6 12 *", "recurring": False, "prompt": "一次性旧任务"}),
            _res("u4", "Scheduled one-shot task dead0001 (0 18 6 12 *).",
                 {"id": "dead0001", "recurring": False, "nextFireAt": (now - 60) * 1000}),
            # 未到期的一次性任务 -> 保留
            _use("u5", "CronCreate", {"cron": "30 20 16 12 *", "recurring": False, "prompt": "今晚 8 点半发周报"}),
            _res("u5", "Scheduled one-shot task live0002 (30 20 16 12 *).",
                 {"id": "live0002", "recurring": False, "nextFireAt": (now + 9000) * 1000}),
            # 创建失败的 -> 忽略
            _use("u6", "CronCreate", {"cron": "bad", "prompt": "坏任务"}),
            _res("u6", "invalid cron", is_error=True),
        ])
        got = crons.collect(p, now=now)
        self.assertEqual([x["id"] for x in got], ["b1da7465", "live0002"])
        self.assertEqual(got[0]["title"], "写今天的日报（工作日）")
        self.assertEqual(got[0]["schedule"], "工作日 22:42")
        self.assertTrue(got[0]["recurring"])
        self.assertEqual(got[1]["title"], "今晚 8 点半发周报")
        self.assertEqual(got[1]["schedule"], "12-16 20:30（一次）")
        self.assertFalse(got[1]["recurring"])

    def test_expired_recurring_job_beyond_max_age_is_dropped(self):
        p = self._write([
            _use("u1", "CronCreate", {"cron": "3 22 * * *", "prompt": "旧周期任务"}, ts="2026-10-01T10:00:00Z"),
            _res("u1", "Scheduled recurring job old11111.",
                 {"id": "old11111", "recurring": True, "maxAgeMs": 30 * 86400 * 1000}, ts="2026-10-01T10:00:01Z"),
        ])
        self.assertEqual(crons.collect(p, now=1797400000), [])  # 超过 30 天自动隐藏

    def test_box_escapes_json_and_missing_path_returns_empty(self):
        self.assertEqual(crons.collect(None), [])
        self.assertEqual(crons.collect(self.tmp / "nope.jsonl"), [])
        item = {"id": "1", "title": 'a"<b>', "schedule": "每天 22:00"}
        out = crons.box([item])
        self.assertNotIn("<b>", out)
        raw = re.search(r'data-crons="([^"]*)"', out)[1]
        self.assertEqual(json.loads(html.unescape(raw)), [item])


if __name__ == "__main__":
    unittest.main()
