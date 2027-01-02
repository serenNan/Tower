"""语音前台的命令行只放行自己那套命令：绕过把关直接跑别的一律拦下。"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT/'tower_plugins/voice/talk/voice_front_gate.js'
OURS = 'python3 -m tower_plugins.voice.talk.voice_dispatch '
FINE = [OURS+'send “论文” “图太小”', OURS+'send "论文" "用户说：图太小；改大点"', OURS+'tasks "M" 2>&1 | head -100', f'cd {ROOT} && '+OURS+'open "语音" "电脑"', OURS+'look 理财', OURS+'window ""',
        OURS+'''mac "点 「保存」在 访达；关闭 微信"''', OURS+'improvise "看内存" </dev/null',
        OURS+"improvise \"看内存\" <<'END'\nps -axo rss,comm | sort -rn | head; echo $(date)\nEND", OURS+"improvise \"看内存\" <<'END' 2>&1\nls\nEND\n", OURS+'send "论文" "说「好的」\n第二行"', OURS+'send "论文" "价格 \\$(5) 元"']
STOP = [OURS+r'tasks "${PATH:b[\$(rm x)]}"', OURS+r'tasks "${PATH:b[\`rm x\`]}"', OURS+'tasks "$[1+1]"', 'cd /tmp/x && '+OURS+'summary', f'cd {ROOT.parent} && '+OURS+'summary', 'ls ~', 'rm -rf x', '', OURS+'tasks "M"; rm x', OURS+'tasks "M" && ls', OURS+'tasks "$(rm x)"', OURS+'tasks "`rm x`"', OURS+'tasks $(ls)', OURS+'tasks "M" | sh', OURS+'tasks "M" > ~/x',
        OURS+'improvise "x" <<END\n$(rm x)\nEND', OURS+"improvise \"x\" <<'END'\nls\nEND\nrm x", OURS+"send \"a\" <<'END'\nls\nEND", 'osascript -e x; '+OURS+'summary', OURS+'tasks "M" &', OURS+'tasks "M"\nrm x',
        'python3 -c "import os"', 'python3 -m tower_plugins.voice.talk.voice_dispatchx send', 'cd /tmp; '+OURS+'summary']


@unittest.skipUnless(shutil.which('node'), '没有 node')
class Gate(unittest.TestCase):
    def test_only_our_own_commands(self):
        code = f'import {{refuse}} from {json.dumps(GATE.as_uri())}; console.log(JSON.stringify({json.dumps(FINE+STOP)}.map(refuse)))'
        ran = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', code], capture_output=True, text=True, timeout=20)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        got = json.loads(ran.stdout)
        for command, reason in zip(FINE, got):
            self.assertEqual(reason, '', command)
        for command, reason in zip(STOP, got[len(FINE):]):
            self.assertTrue(reason, command)


if __name__ == '__main__':
    unittest.main()
