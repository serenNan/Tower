"""AI 自己从共用上传目录翻出来的图先拦一次（PreToolUse 拦截）。"""
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tower_app.features.sessions.rule_guards import upload_guard

HOOK = Path(upload_guard.__file__).resolve()
PYTHON = shutil.which("python3") or "python3"
NAME = "101112-粘贴-101110.png"
PATH = f"/work/tower/.local/uploads/20300102/{NAME}"


def user(text, **more):
    return {"type": "user", "message": {"role": "user", "content": text}, **more}


def result(text, error=False, **more):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "content": text, "is_error": error}]}, **more}


LISTED = result(f"{NAME}\n090807-旧图.png")


class UploadGuardTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.dir / "guard.log"

    def hook(self, *rows, path=PATH, tool="Read", ascii=False, real=False, **more):
        """real=True 按 hook 的真实调用方式起子进程；其余在本进程里跑同一个 main()，省时间。"""
        talk = self.dir / "talk.jsonl"
        talk.write_text("".join(json.dumps(r, ensure_ascii=ascii) + "\n" for r in rows), encoding="utf-8")
        event = {"tool_name": tool, "tool_input": {"file_path": path}, "transcript_path": str(talk), "session_id": "abcdefgh-1", **more}
        env = {"TOWER_UPLOAD_GUARD_LOG": str(self.log)}
        if real:
            r = subprocess.run([PYTHON, str(HOOK)], input=json.dumps(event), capture_output=True, text=True, timeout=30, cwd="/", env={**os.environ, **env})
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            out = r.stdout
        else:
            with mock.patch.dict(os.environ, env), mock.patch("sys.stdin", io.StringIO(json.dumps(event))), redirect_stdout(io.StringIO()) as buf:
                upload_guard.main()
            out = buf.getvalue()
        return json.loads(out)["hookSpecificOutput"] if out.strip() else None

    def test_replay_of_reading_a_picture_sent_to_another_session(self):
        """回放：用户问一票单子，它顺手列了上传目录，下一步就去读最新那张。"""
        out = self.hook(user("请帮我查一下这票：港口没有改动，客户样本里也没有显示港口，是什么原因？"), LISTED, real=True)
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn(NAME, out["permissionDecisionReason"])
        self.assertIn(NAME, self.log.read_text())
        self.assertNotIn("港口", self.log.read_text())

    def test_second_try_after_being_told_goes_through(self):
        said = [user("查一下这票"), LISTED]
        reason = self.hook(*said)["permissionDecisionReason"]
        self.assertIsNone(self.hook(*said, result(reason, error=True), real=True))
        self.assertIsNotNone(self.hook(*said, result(reason, error=True), path=PATH.replace("101112", "101113")))

    def test_picture_named_by_someone_is_read(self):
        text = f"看下这个按钮\n\n[附 1 个文件]\n{PATH}"
        for row in (user(text), user([{"type": "text", "text": text}]), {"type": "queue-operation", "operation": "enqueue", "content": text},
                    {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text}}):
            for old in ([], [user("后来的话")] * 9):
                for ascii in (False, True):
                    self.assertIsNone(self.hook(row, *old, ascii=ascii))

    def test_picture_attached_without_its_path_in_the_text(self):
        """粘贴的图，来话里只有占位，路径在程序补的那一行里。"""
        self.assertIsNone(self.hook(user("[Image #1] [附 1 个文件]"), user([{"type": "text", "text": f"[Image: source: {PATH}]"}], isMeta=True)))

    def test_summary_and_program_notes_are_not_the_user_asking(self):
        for more in ({"isCompactSummary": True}, {"isMeta": True}):
            self.assertIsNotNone(self.hook(user("用户让看截图，在 .local/uploads 里", **more), user("查一下这票"), LISTED))

    def test_path_written_in_a_document_it_read(self):
        doc = result("见截图", toolUseResult={"type": "text", "file": {"filePath": "/x/交接.md", "content": f"截图：{PATH}"}})
        self.assertIsNone(self.hook(user("接着交接书做"), doc))

    def test_task_book_printed_by_a_command(self):
        for line in (f"截图：{PATH}", f"- 聊天截图 {NAME}：官网登录页", f"交接.md:12:附图 {PATH}，先看", f"- {PATH}", f"1. {PATH}", f"Screenshot: {PATH}"):
            self.assertIsNone(self.hook(user("照任务书做"), result(f"# 任务\n{line}\n完")), line)

    def test_every_way_of_listing_the_folder_is_still_a_guess(self):
        for line in (NAME, PATH, f"  {NAME}  ", f"-rw-r--r--@  1 someone  staff  138032 Jan  2 10:11 {NAME}", f"3807 uploads/20300102/{NAME}",
                     f"48K\t{PATH}", f'"{PATH}",', f"941199 Jan  2 10:11 {NAME}", f"2419x1512 20300102/{NAME}",
                     f"a.png  {NAME}  说明.docx", f"a.png, {NAME}, 旧图.png", f"8123 -rw-r--r-- 1 someone staff 9 Jan 2 10:11 {NAME}", f"{NAME}*",
                     f"├── {NAME}", f"{PATH}: PNG image data, 800 x 600, 8-bit/color RGBA", f'["{PATH}", "/x/旧图.png"]',
                     f"/work/我的 目录/.local/uploads/20300102/{NAME}", f"-rw-r--r-- 1 someone staff 9 1月 2 10:11 {NAME}"):
            for text in (line, f"别的文件.png\n{line}\n再一个.png"):
                self.assertIsNotNone(self.hook(user("查一下这票"), result(text)), line)

    def test_many_names_on_one_line_cut_anywhere(self):
        for pad in range(30):
            line = json.dumps(["x" * pad + ".png", NAME, *["090807-粘贴-旧的.png"] * 40], ensure_ascii=False)
            self.assertIsNotNone(self.hook(user("查一下这票"), result(line)), pad)

    def test_picture_queued_while_it_was_busy(self):
        row = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "[Image #2]", "inlinedImagePaths": [PATH]}}
        self.assertIsNone(self.hook(row))

    def test_loosely_asked_to_look_at_a_picture(self):
        for text in ("看我刚上传的那张图", "你自己去上传目录里找", "读一下最新的截图", "分析一下我发的照片", "这张截图里按钮歪了", "截图里的编号对吗", f"看我刚传的图\n\n[附 1 个文件]\n{PATH[:-4]}.pdf", "check the latest screenshot 看 screenshot"):
            self.assertIsNone(self.hook(user(text), LISTED), text)
        for text in ("这票的截单时间不对", "把意图写清楚", "看清楚客户的意图", "继续"):
            self.assertIsNotNone(self.hook(user(text), LISTED), text)

    def test_name_with_quotes_or_spaces_is_not_locked_forever(self):
        for name in ('他说"好".png', "a b 截图.png"):
            path = PATH.replace(NAME, name)
            for ascii in (False, True):
                self.assertIsNone(self.hook(user(f"看 {path}"), *[user(f"第{i}句") for i in range(4)], path=path, ascii=ascii))
                asked = user("查一下这票")
                reason = self.hook(asked, path=path, ascii=ascii)["permissionDecisionReason"]
                self.assertIsNone(self.hook(asked, result(reason, error=True), path=path, ascii=ascii))

    def test_attaching_one_picture_does_not_open_the_others(self):
        for name in ("别的.png", "别 的.png"):
            self.assertIsNotNone(self.hook(user(f"看下这张图\n\n[附 1 个文件]\n{PATH.replace(NAME, name)}"), LISTED))

    def test_queued_twice_and_program_lines_do_not_use_up_the_count(self):
        rows = [user("看我刚上传的那张图")]
        for text in ("再查下一票", "顺便对下时间"):
            rows += [{"type": "queue-operation", "operation": "enqueue", "content": text},
                     {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text}}]
        self.assertIsNone(self.hook(*rows, user("<command-name>/model</command-name>"), user("[Request interrupted by user]"), LISTED))

    def test_very_long_lines_do_not_hang(self):
        start = time.monotonic()
        for piece in ("/a", "/ ", "a.", "看", "/uploads/"):
            self.hook(user(piece * 100000), result(piece * 100000 + f" {NAME}"))
        self.assertLess(time.monotonic() - start, 5)

    def test_old_request_does_not_open_the_door_forever(self):
        self.assertIsNotNone(self.hook(user("看我刚上传的那张图"), *[user(f"查第{i}票") for i in range(3)], LISTED))
        self.assertIsNone(self.hook(user("看我刚上传的那张图"), *[user("<task-notification> 跑完了")] * 5, LISTED))

    def test_other_places_tools_and_children_are_left_alone(self):
        rows = [user("查一下这票"), LISTED]
        for path in ("/Users/x/Desktop/截屏录屏/a.png", "/work/tower/.local/素材/a.png", PATH.replace(".png", ".docx"), ""):
            self.assertIsNone(self.hook(*rows, path=path), path)
        self.assertIsNone(self.hook(*rows, tool="Bash"))
        self.assertIsNone(self.hook(*rows, agent_id="child"))

    def test_anything_broken_lets_it_through(self):
        for text in ("", "不是 JSON", "[]", json.dumps({"tool_name": "Read", "tool_input": {"file_path": PATH}, "transcript_path": "/没有/x"})):
            r = subprocess.run([PYTHON, str(HOOK)], input=text, capture_output=True, text=True, timeout=30)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
