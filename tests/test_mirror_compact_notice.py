"""压缩后对话页只留一行「上下文已压缩」：摘要、重新附带的文件行、空闲压缩英文提示都不显示，摘要也不算用户消息。

夹具形状取自真实 Claude transcript（CLI 2.1.328）：boundary → 摘要 user（isCompactSummary）→ file/compact_file_reference
附件 → 空闲压缩时再来一条 informational notice。"""
import json
import tempfile
import unittest
from pathlib import Path

import tests.test_mirror_sessions as S
import tower_plugins.telegram.tg_turn as tg_turn
import tower_plugins.live_progress.mirror_todo_tail as tail
import tower_app.features.web.chat.mirror_branch as branch
import tower_app.features.web.chat.mirror_bubbles as mirror_bubbles
from tower_app.features.web.chat.mirror_transcript_parse import _parse
from tower_app.features.web.core.mirror_transcript import _entry

SUMMARY = "This session is being continued from a previous conversation that ran out of context. Summary: PRIVATE"
IDLE = 'Compacted while idle, before the prompt cache expired · turn off with "idleCompaction": false in settings.json'


def user(text, ts, **kw):
    return dict(type="user", uuid="u" + ts, timestamp=ts, message=dict(role="user", content=text), **kw)


def group(trigger="auto", idle=False):
    out = [dict(type="system", subtype="compact_boundary", content="Conversation compacted", level="info",
                timestamp="2026-11-19T16:07:12.699Z", compactMetadata=dict(trigger=trigger)),
           dict(type="attachment", timestamp="t", attachment=dict(type="instructions", content="PRIVATE")),
           user(SUMMARY, "2026-11-19T16:07:12.385Z", isCompactSummary=True, isVisibleInTranscriptOnly=True)]
    out += [dict(type="attachment", timestamp="t", attachment=a) for a in (
        dict(type="file", displayPath="a.md", content=dict(type="text", file=dict(numLines=41))),
        dict(type="already_read_file", displayPath="b.md", content=dict(type="file_unchanged")),
        dict(type="compact_file_reference", displayPath="c.py"))]
    if idle:
        out.append(dict(type="system", subtype="informational", level="notice", content=IDLE, timestamp="t"))
    return out


def parse(objs):
    return _parse([json.dumps(o) for o in objs])


class TestCompactNotice(unittest.TestCase):
    def rows(self, **kw):
        objs = [user("前问", "1")] + group(**kw) + [user("后问", "9")]
        return [(m[0], m[1], m[2]) for m in parse(objs)]

    def test_whole_group_folds_into_one_row(self):
        self.assertEqual(self.rows(), [("me", "", "前问"), ("compact", "", "上下文已压缩"), ("me", "", "后问")])

    def test_idle_notice_merges_into_the_row(self):
        self.assertEqual(self.rows(idle=True)[1], ("compact", "idle", "上下文已压缩"))

    def test_manual_trigger_is_marked(self):
        self.assertEqual(self.rows(trigger="manual")[1], ("compact", "manual", "上下文已压缩"))

    def test_attachments_before_a_real_message_still_show_after_compact(self):
        got = parse(group() + [user("后问", "9"), dict(type="attachment", timestamp="t",
                    attachment=dict(type="file", displayPath="late.md", content=dict(type="text", file=dict(numLines=3))))])
        self.assertEqual([m[2] for m in got], ["上下文已压缩", "后问", "Read late.md (3 lines)"])

    def test_summary_is_not_a_user_message_anywhere(self):
        summary = group()[2]
        self.assertIsNone(_entry(summary))
        self.assertEqual(branch._user(summary), "")
        self.assertFalse(tail._human(summary))
        self.assertEqual(tg_turn._inbound_text(summary), "")
        self.assertEqual(tg_turn._find_last_real_user([user("真问", "1"), summary]), (0, "真问"))
        self.assertEqual([m[2] for m in S.ms._parse([json.dumps(o) for o in group()])], ["上下文已压缩"])

    def test_session_lists_do_not_count_the_row(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "fake.jsonl"
            path.write_text("\n".join(json.dumps(o) for o in [user("前问", "1")] + group()) + "\n")
            self.assertEqual([m[2] for m in S.ms.messages(str(path))], ["前问"])
            self.assertEqual(S.ms._last(str(path)), "前问")

    def test_bubble_is_one_highlighted_line_without_english_or_summary(self):
        _, html = mirror_bubbles._bubble("compact", "idle", "上下文已压缩", "2026-11-19T16:07:12.699Z")
        self.assertIn('class="b cmpd"', html)
        self.assertRegex(html, r"上下文已压缩 · \d\d:\d\d（空闲时自动）")
        for bad in ("This session", "Compacted", "idleCompaction", "Referenced", "wm"):
            self.assertNotIn(bad, html)


if __name__ == "__main__":
    unittest.main()
