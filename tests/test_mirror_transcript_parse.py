"""公开系统/附件白名单及混合内容块顺序。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.chat.mirror_transcript_parse import _parse


def parse(*objects):
    return _parse([json.dumps(o) for o in objects])


def assistant(*blocks):
    return dict(type="assistant", uuid="a", timestamp="t", message=dict(role="assistant", content=list(blocks)))


class TestTranscriptParse(unittest.TestCase):
    def test_codex_abort_notice_hidden_but_quote_kept(self):
        notice = '<turn_aborted>\nThe user interrupted the previous turn on purpose.\n</turn_aborted>'
        texts = ['测试', notice, notice + ' 是什么？']
        got = parse(*(dict(type='response_item', payload=dict(type='message', role='user',
                    content=[dict(type='input_text', text=text)])) for text in texts))
        self.assertEqual([item[2] for item in got], [texts[0], texts[2]])

    def test_verified_system_notices_only(self):
        got = parse(
            dict(type="system", subtype="compact_boundary", content="Conversation compacted", timestamp="1"),
            dict(type="system", subtype="microcompact_boundary", content="hidden"),
            dict(type="system", subtype="informational", level="notice", content="Public notice", timestamp="2"),
            dict(type="system", subtype="informational", level="warning", content="Public warning", timestamp="3"),
            dict(type="system", subtype="informational", level="unknown", content="hidden"),
            dict(type="system", subtype="other", content="hidden"))
        self.assertEqual([m[2] for m in got], ["上下文已压缩", "Public notice", "Public warning"])

    def test_file_attachment_has_title_and_statistics_without_body(self):
        got = parse(*[dict(type="attachment", timestamp="t", attachment=a) for a in [
            dict(type="file", displayPath="a.txt", content=dict(type="text", file=dict(numLines=7, content="PRIVATE")), truncated=True),
            dict(type="already_read_file", displayPath="b.txt", content=dict(type="file_unchanged")),
            dict(type="compact_file_reference", displayPath="c.txt"),
            dict(type="instructions", content="PRIVATE"),
        ]])
        self.assertEqual([m[2] for m in got], ["Read a.txt (7+ lines)", "Read b.txt (unchanged)", "Referenced file c.txt"])

    def test_mixed_text_tools_and_image_keep_block_order(self):
        image = dict(type="image", source=dict(type="base64", media_type="image/png", data="QUJD"))
        got = parse(assistant(dict(type="text", text="Before"),
            dict(type="tool_use", id="cmd", name="Bash", input=dict(command="echo ok")),
            dict(type="text", text="After"), image),
            dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="cmd", content="ok")])))
        self.assertEqual([m[0] for m in got], ["ai", "tools", "ai"])
        self.assertEqual([got[0][2], got[2][2]], ["Before", "After"])
        self.assertEqual(got[1][1][0]["out"]["head"], ["ok"])
        self.assertEqual(got[2][4], [("image/png", "QUJD")])

    def test_adjacent_tools_stay_grouped_and_queue_renders_once(self):
        got = parse(assistant(*[dict(type="tool_use", id=str(i), name="Bash", input=dict(command="true")) for i in range(2)]),
            dict(type="queue-operation", operation="enqueue", content="Queued"),
            dict(type="queue-operation", operation="remove", content="Queued"),
            dict(type="attachment", timestamp="early", attachment=dict(type="queued_command", prompt="Queued")))
        self.assertEqual([m[0] for m in got], ["tools", "me"])
        self.assertEqual(len(got[0][1]), 2)
        self.assertEqual(got[1][2], "Queued")

    def test_source_ids_distinguish_equal_blocks_and_deduplicate_replayed_record(self):
        message = assistant(dict(type="text", text="A"), dict(type="text", text="A"))
        got = parse(message, message)
        self.assertEqual([m[2] for m in got], ["A", "A"])
        self.assertNotEqual(got[0][6]["id"], got[1][6]["id"])
        self.assertEqual([m[6]["id"] for m in parse(message)], [m[6]["id"] for m in got])

    def test_image_in_next_message_does_not_attach_to_previous_source(self):
        image = dict(type="image", source=dict(type="base64", media_type="image/png", data="QUJD"))
        got = parse(assistant(dict(type="text", text="A")),
                    dict(assistant(image), uuid="b"))
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0][4], [])
        self.assertEqual(got[1][4], [("image/png", "QUJD")])

    def test_sidechain_and_unverified_metadata_stay_hidden(self):
        got = parse(dict(type="system", subtype="informational", level="notice", content="PRIVATE", isSidechain=True),
                    dict(type="attachment", isSidechain=True, attachment=dict(type="queued_command", prompt="PRIVATE")),
                    dict(type="user", isMeta=True, message=dict(content="PRIVATE")),
                    assistant(dict(type="thinking", thinking="PRIVATE")))
        self.assertEqual(got, [])

    def test_user_multi_images_and_text_merge_into_single_bubble(self):
        img1 = dict(type="image", source=dict(type="base64", media_type="image/png", data="QUJD"))
        img2 = dict(type="image", source=dict(type="base64", media_type="image/png", data="REVG"))
        txt = dict(type="text", text="[Image #1] [Image #2]\n\n[附 2 个文件]\n/a.png\n/b.png")
        for name, blocks, want_text in (
            ("imgs_before_text", [img1, img2, txt], txt["text"]),
            ("text_before_imgs", [txt, img1, img2], txt["text"]),
            ("imgs_only", [img1, img2], ""),
        ):
            with self.subTest(name=name):
                got = parse(dict(type="user", uuid="u1", timestamp="t1", message=dict(role="user", content=blocks)))
                self.assertEqual(len(got), 1, got)
                self.assertEqual(got[0][0], "me")
                self.assertEqual(got[0][2], want_text)
                self.assertEqual(got[0][4], [("image/png", "QUJD"), ("image/png", "REVG")])
