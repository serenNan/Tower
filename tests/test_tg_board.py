"""tg_board.sh 的单测: 真跑 sh 脚本，用 CURL= 注入假 curl、TG_BOARD_STATE= 注入隔离状态文件。
假 curl 只记录参数（URL 里的 bot token 一律打码，绝不落盘/断言真 token）并按方法名回放可控的假响应。
全程零真实 Telegram Bot API 调用。
"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/tg_board.sh"

FAKE_CURL = r"""#!/bin/sh
# 假 curl：记录调用参数（token 打码）到 FAKE_CURL_LOG，按方法名回放响应。
METHOD=""
for a in "$@"; do
  case "$a" in
    */sendMessage) METHOD=sendMessage ;;
    */pinChatMessage) METHOD=pinChatMessage ;;
    */unpinChatMessage) METHOD=unpinChatMessage ;;
    */deleteMessage) METHOD=deleteMessage ;;
  esac
done

line=""
for a in "$@"; do
  case "$a" in
    https://api.telegram.org/bot*)
      a=$(printf '%s' "$a" | sed -E 's#(/bot)[^/]+/#\1REDACTED/#')
      ;;
  esac
  line="$line$a	"
done
printf '%s\n' "$line" >> "$FAKE_CURL_LOG"

case "$METHOD" in
  sendMessage) RESPFILE=${FAKE_CURL_RESP_SEND:-} EXITCODE=${FAKE_CURL_EXIT_SEND:-0} ;;
  pinChatMessage) RESPFILE=${FAKE_CURL_RESP_PIN:-} EXITCODE=${FAKE_CURL_EXIT_PIN:-0} ;;
  unpinChatMessage) RESPFILE=${FAKE_CURL_RESP_UNPIN:-} EXITCODE=${FAKE_CURL_EXIT_UNPIN:-0} ;;
  deleteMessage) RESPFILE=${FAKE_CURL_RESP_DELETE:-} EXITCODE=${FAKE_CURL_EXIT_DELETE:-0} ;;
  *) RESPFILE="" EXITCODE=0 ;;
esac

if [ -n "$EXITCODE" ] && [ "$EXITCODE" != "0" ]; then
  exit "$EXITCODE"
fi
if [ -n "$RESPFILE" ]; then
  cat "$RESPFILE"
else
  MID=${FAKE_CURL_MSG_ID:-555}
  CID=${FAKE_CURL_CHAT_ID:-424242}
  printf '{"ok":true,"result":{"message_id":%s,"chat":{"id":%s}}}' "$MID" "$CID"
fi
"""


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TgBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        td = Path(self.tmpdir.name)
        self.curl_path = td / "fake_curl.sh"
        self.curl_path.write_text(FAKE_CURL, encoding="utf-8")
        self.curl_path.chmod(0o755)
        self.log_path = td / "curl.log"
        self.state_path = td / "tg-board.json"

    def tearDown(self):
        self.tmpdir.cleanup()

    def fake_home(self):
        """脚本会 source $HOME 下的 telegram .env：用假 HOME，别读真 token/会话号。"""
        home = Path(self.tmpdir.name) / "home"
        if not home.exists():
            (home / ".claude/channels/telegram").mkdir(parents=True)
            (home / ".claude/channels/telegram/.env").write_text("TELEGRAM_BOT_TOKEN=fake\n", encoding="utf-8")
        return str(home)

    def run_board(self, text, extra_env=None):
        env = dict(os.environ)
        env["CURL"] = str(self.curl_path)
        env["FAKE_CURL_LOG"] = str(self.log_path)
        env["TG_BOARD_STATE"] = str(self.state_path)
        env["TELEGRAM_CHAT_ID"] = "424242"
        env["HOME"] = self.fake_home()
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["sh", str(SCRIPT)], input=text, capture_output=True, text=True, env=env,
        )

    def log_lines(self):
        if not self.log_path.exists():
            return []
        return [ln for ln in self.log_path.read_text(encoding="utf-8").splitlines() if ln]

    def write_state(self, chat_id, message_id, text_hash):
        # 键名跟脚本的写路径（last_hash）对齐，模拟脚本自己产出的状态文件。
        self.state_path.write_text(
            json.dumps({"chat_id": chat_id, "message_id": message_id, "last_hash": text_hash}),
            encoding="utf-8",
        )


class TestChatIdConfig(TgBoardTestCase):
    """私聊号不再有写死兜底：读 TELEGRAM_CHAT_ID（环境变量 > .local/tower.env），状态文件里的 chat_id 优先。"""

    def run_without_chat(self, text):
        env = dict(os.environ, CURL=str(self.curl_path), FAKE_CURL_LOG=str(self.log_path),
                   TG_BOARD_STATE=str(self.state_path), HOME=self.fake_home())
        env.pop("TELEGRAM_CHAT_ID", None)
        return subprocess.run(["sh", str(SCRIPT)], input=text, capture_output=True, text=True, env=env)

    def test_missing_chat_id_errors_before_any_request(self):
        result = self.run_without_chat("看板")
        self.assertEqual(result.returncode, 2)
        self.assertIn("TELEGRAM_CHAT_ID", result.stderr)
        self.assertIn("tower.env", result.stderr)
        self.assertEqual(self.log_lines(), [])

    def test_state_file_chat_id_works_without_config(self):
        self.write_state(424242, 7, "oldhash")
        result = self.run_without_chat("新看板")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any("chat_id=424242" in ln for ln in self.log_lines()))

    def test_chat_id_from_tower_env_file(self):
        cfg = Path(self.tmpdir.name) / "tower.env"
        cfg.write_text("TELEGRAM_CHAT_ID=424242\n", encoding="utf-8")
        env = dict(os.environ, CURL=str(self.curl_path), FAKE_CURL_LOG=str(self.log_path),
                   TG_BOARD_STATE=str(self.state_path), TOWER_LOCAL_ENV=str(cfg), HOME=self.fake_home())
        env.pop("TELEGRAM_CHAT_ID", None)
        r = subprocess.run(["sh", str(SCRIPT)], input="看板", capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(any("chat_id=424242" in ln for ln in self.log_lines()))


class TestFirstSend(TgBoardTestCase):
    def test_first_send_calls_send_then_pin_with_disable_notification(self):
        text = "看板：任务A 进行中"
        result = self.run_board(text)

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.log_lines()
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("/sendMessage", lines[0])
        self.assertIn("/pinChatMessage", lines[1])
        self.assertIn("disable_notification=true", lines[0])
        self.assertIn("disable_notification=true", lines[1])
        self.assertNotIn("/deleteMessage", lines[0] + lines[1])

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["message_id"], 555)
        self.assertEqual(state["chat_id"], 424242)
        self.assertEqual(state["last_hash"], sha256(text))


class TestRefresh(TgBoardTestCase):
    def test_refresh_deletes_old_then_send_then_pin(self):
        old_text = "看板：任务A 进行中"
        new_text = "看板：任务A 已完成"
        self.write_state(424242, 999, sha256(old_text))

        result = self.run_board(new_text)

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.log_lines()
        self.assertEqual(len(lines), 4, lines)
        self.assertIn("/unpinChatMessage", lines[0])
        self.assertIn("message_id=999", lines[0])
        self.assertIn("/deleteMessage", lines[1])
        self.assertIn("message_id=999", lines[1])
        self.assertIn("/sendMessage", lines[2])
        self.assertIn("/pinChatMessage", lines[3])
        joined = "\n".join(lines)
        self.assertNotIn("/editMessageText", joined)

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["message_id"], 555)
        self.assertEqual(state["last_hash"], sha256(new_text))

    def test_delete_failure_is_ignored_and_refresh_still_succeeds(self):
        old_text = "看板：任务A 进行中"
        new_text = "看板：任务A 已完成"
        self.write_state(424242, 999, sha256(old_text))

        del_resp = Path(self.tmpdir.name) / "del_fail.json"
        del_resp.write_text(
            json.dumps({"ok": False, "description": "message to delete not found"}),
            encoding="utf-8",
        )

        result = self.run_board(new_text, extra_env={"FAKE_CURL_RESP_DELETE": str(del_resp)})

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.log_lines()
        self.assertEqual(len(lines), 4, lines)
        self.assertIn("/unpinChatMessage", lines[0])
        self.assertIn("/deleteMessage", lines[1])
        self.assertIn("/sendMessage", lines[2])
        self.assertIn("/pinChatMessage", lines[3])

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["message_id"], 555)
        self.assertEqual(state["last_hash"], sha256(new_text))


class TestUnpin(TgBoardTestCase):
    def test_refresh_unpins_old_message_before_delete(self):
        old_text = "看板：任务A 进行中"
        new_text = "看板：任务A 已完成"
        self.write_state(424242, 999, sha256(old_text))

        del_resp = Path(self.tmpdir.name) / "del_fail.json"
        del_resp.write_text(
            json.dumps({"ok": False, "description": "message to delete not found"}),
            encoding="utf-8",
        )

        result = self.run_board(new_text, extra_env={"FAKE_CURL_RESP_DELETE": str(del_resp)})

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.log_lines()
        unpin_idx = next(i for i, ln in enumerate(lines) if "/unpinChatMessage" in ln)
        delete_idx = next(i for i, ln in enumerate(lines) if "/deleteMessage" in ln)
        self.assertIn("message_id=999", lines[unpin_idx])
        self.assertLess(unpin_idx, delete_idx)

    def test_unpin_failure_does_not_block_refresh(self):
        old_text = "看板：任务A 进行中"
        new_text = "看板：任务A 已完成"
        self.write_state(424242, 999, sha256(old_text))

        unpin_resp = Path(self.tmpdir.name) / "unpin_fail.json"
        unpin_resp.write_text(
            json.dumps({"ok": False, "description": "message not pinned"}),
            encoding="utf-8",
        )

        result = self.run_board(new_text, extra_env={"FAKE_CURL_RESP_UNPIN": str(unpin_resp)})

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.log_lines()
        self.assertTrue(any("/unpinChatMessage" in ln for ln in lines))
        self.assertTrue(any("/sendMessage" in ln for ln in lines))
        self.assertTrue(any("/pinChatMessage" in ln for ln in lines))

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["message_id"], 555)
        self.assertEqual(state["last_hash"], sha256(new_text))

    def test_unpin_curl_nonzero_exit_does_not_block_refresh(self):
        old_text = "看板：任务A 进行中"
        new_text = "看板：任务A 已完成"
        self.write_state(424242, 999, sha256(old_text))

        result = self.run_board(new_text, extra_env={"FAKE_CURL_EXIT_UNPIN": "1"})

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.log_lines()
        self.assertTrue(any("/unpinChatMessage" in ln for ln in lines))
        self.assertTrue(any("/sendMessage" in ln for ln in lines))
        self.assertTrue(any("/pinChatMessage" in ln for ln in lines))

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["message_id"], 555)
        self.assertEqual(state["last_hash"], sha256(new_text))

    def test_first_send_does_not_call_unpin(self):
        text = "看板：任务A 进行中"
        result = self.run_board(text)

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.log_lines()
        self.assertFalse(any("/unpinChatMessage" in ln for ln in lines))


class TestSkipUnchanged(TgBoardTestCase):
    def test_unchanged_text_skips_without_any_api_call(self):
        text = "看板：任务A 进行中"
        self.write_state(424242, 999, sha256(text))

        result = self.run_board(text)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log_lines(), [])
        self.assertFalse(self.log_path.exists())


class TestSendFailure(TgBoardTestCase):
    def test_send_message_failure_exits_nonzero_and_state_untouched(self):
        text = "看板：任务A 进行中"
        send_resp = Path(self.tmpdir.name) / "send_fail.json"
        send_resp.write_text(
            json.dumps({"ok": False, "description": "chat not found"}), encoding="utf-8",
        )

        result = self.run_board(text, extra_env={"FAKE_CURL_RESP_SEND": str(send_resp)})

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("chat not found", result.stderr)
        self.assertFalse(self.state_path.exists())

        lines = self.log_lines()
        self.assertEqual(len(lines), 1)
        self.assertIn("/sendMessage", lines[0])


class TestPinFailure(TgBoardTestCase):
    def test_pin_failure_exits_nonzero_but_state_already_holds_new_message(self):
        # send 已成功发出去，pin 才失败：状态文件必须已经记下新 message_id，
        # 否则下次刷新认不出这条、旧消息永远删不掉，留下孤儿看板。
        # hash 必须留空串（不是这次的文本 hash）——置顶没真正成功，
        # 不能让下次同文本被误判为「没变」而跳过重试。
        text = "看板：任务A 进行中"
        pin_resp = Path(self.tmpdir.name) / "pin_fail.json"
        pin_resp.write_text(
            json.dumps({"ok": False, "description": "message can't be pinned"}),
            encoding="utf-8",
        )

        result = self.run_board(text, extra_env={"FAKE_CURL_RESP_PIN": str(pin_resp)})

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("message can't be pinned", result.stderr)

        lines = self.log_lines()
        self.assertEqual(len(lines), 2)
        self.assertIn("/sendMessage", lines[0])
        self.assertIn("/pinChatMessage", lines[1])

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["message_id"], 555)
        self.assertEqual(state["chat_id"], 424242)
        self.assertEqual(state["last_hash"], "")

    def test_pin_failure_then_retry_succeeds_and_third_run_skips(self):
        # 毛病1 复现：置顶失败后同文本再刷新一次，必须真的重试（不能被「文本未变」
        # 误判跳过），并先删掉第一次那条孤儿消息；置顶真正成功后，第三次同文本
        # 才该跳过。
        text = "看板：任务A 进行中"
        pin_fail = Path(self.tmpdir.name) / "pin_fail.json"
        pin_fail.write_text(
            json.dumps({"ok": False, "description": "message can't be pinned"}),
            encoding="utf-8",
        )

        first = self.run_board(text, extra_env={"FAKE_CURL_RESP_PIN": str(pin_fail)})
        self.assertNotEqual(first.returncode, 0, first.stderr)
        first_lines = self.log_lines()
        self.assertEqual(len(first_lines), 2, first_lines)
        self.assertIn("/sendMessage", first_lines[0])
        self.assertIn("/pinChatMessage", first_lines[1])
        self.log_path.unlink()

        second = self.run_board(text)  # pin 这次用默认假响应，成功
        self.assertEqual(second.returncode, 0, second.stderr)
        second_lines = self.log_lines()
        self.assertEqual(len(second_lines), 4, second_lines)
        self.assertIn("/unpinChatMessage", second_lines[0])
        self.assertIn("message_id=555", second_lines[0])  # 第一次 sendMessage 留下的孤儿
        self.assertIn("/deleteMessage", second_lines[1])
        self.assertIn("message_id=555", second_lines[1])
        self.assertIn("/sendMessage", second_lines[2])
        self.assertIn("/pinChatMessage", second_lines[3])
        self.log_path.unlink()

        third = self.run_board(text)  # 置顶已真正成功，同文本该跳过
        self.assertEqual(third.returncode, 0, third.stderr)
        self.assertEqual(self.log_lines(), [])


class TestOnlineStateShape(TgBoardTestCase):
    def test_real_hand_seeded_state_file_takes_refresh_branch(self):
        # 复刻用户手工首发后留下的真实 .local/tg-board.json 形态：
        # {"chat_id": 424242, "message_id": 1419, "last_hash": ""}
        # last_hash 为空串，跟当前文本 hash 必不相等 -> 不能被误判为"没变"而跳过，
        # 且要认得已有 message_id 走"删旧发新"分支，而不是当成首发。
        self.state_path.write_text(
            json.dumps({"chat_id": 424242, "message_id": 1419, "last_hash": ""}),
            encoding="utf-8",
        )

        result = self.run_board("看板：真实首发后的第一次刷新")

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.log_lines()
        self.assertEqual(len(lines), 4, lines)
        self.assertIn("/unpinChatMessage", lines[0])
        self.assertIn("message_id=1419", lines[0])
        self.assertIn("/deleteMessage", lines[1])
        self.assertIn("message_id=1419", lines[1])
        self.assertIn("/sendMessage", lines[2])
        self.assertIn("/pinChatMessage", lines[3])

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["message_id"], 555)
        self.assertEqual(state["last_hash"], sha256("看板：真实首发后的第一次刷新"))


if __name__ == "__main__":
    unittest.main()
