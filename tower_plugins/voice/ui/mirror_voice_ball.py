"""灵动岛跑不了网页，光球要用图：照总表（mirror_voice_look.py）现画，一格格横着排成一张，连同每种状态怎么动，每次锁屏随语音脚本带给手机。
改了总表、重启服务，岛上就跟着变。刚装好、还没带来过的手机用 App 自带的那份，改了总表要重画：python3 -m tower_plugins.voice.ui.mirror_voice_ball"""
import base64
import json
import subprocess
import tempfile
import threading
from pathlib import Path

from tower_plugins.voice.talk import log, operation
from tower_app.features.web.core import ui_theme
from .mirror_voice_look import BALL, LOOKS, cells, play

ROOT = Path(__file__).resolve().parents[3]
SHELL, BUNDLED = ROOT / 'tests/tools/playwright_shell.mjs', ROOT / 'ios/TowerMirror/Sources/Widget/VoiceBallLook.json'
SIZE = 28      # 一格多大，三倍清晰度；和 App 的 VoiceBallLook 一致，不一样它不存
_lock, _look = threading.Lock(), None      # None：还没画过


def page():
    colors = ui_theme.TOKENS.replace('@media (prefers-color-scheme:dark)', '@media all')      # 岛是黑的，用深色那套
    row = ''.join(f'<i class="{part}" data-phase="{LOOKS[name]["on"][0]}"><span class="ball"></span></i>' for name, part in cells())
    return (f'<!doctype html><style>{colors}:root{{--card:#0000}}body{{background:none;display:flex}}{BALL}'
            f'.ball{{width:{SIZE}px;height:{SIZE}px;transform:none!important;scale:none!important}}.ball,.ball:before{{animation:none!important}}.tint .ball:after,.shine .ball:before{{display:none}}</style>{row}')


def render():
    shell = json.loads(subprocess.run(['node', str(SHELL)], capture_output=True, text=True, timeout=20, check=True).stdout)['shell']
    with tempfile.TemporaryDirectory() as folder:
        draft, picture = Path(folder) / 'ball.html', Path(folder) / 'ball.png'
        draft.write_text(page())
        done = subprocess.run([shell, '--default-background-color=00000000', '--hide-scrollbars', '--force-device-scale-factor=3', f'--user-data-dir={folder}/profile',
                               f'--window-size={SIZE*len(cells())},{SIZE}', f'--screenshot={picture}', draft.as_uri()], capture_output=True, text=True, timeout=60)
        if done.returncode or not picture.exists():      # 半路退出留下的半张也不要
            raise RuntimeError(f'浏览器没出图，退出 {done.returncode}：{done.stderr[-200:]}')
        return picture.read_bytes()


def make():
    return dict(image=base64.b64encode(render()).decode(), play=play())


@operation
def _draw():
    global _look
    try:
        _look = make()
        log('灵动岛的光球画好了', 0)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        log(f'灵动岛的光球没画成，手机接着用原来那张；重启服务会再画一次。{type(error).__name__} {error}'.replace('\n', ' ')[:300], -1)


def look():
    """画好的图和每种状态怎么动。还没画就先给空的、转到后台画，下回就有；没画成不反复试。"""
    global _look
    with _lock:
        if _look is None:
            _look = {}
            threading.Thread(target=_draw, daemon=True).start()
    return _look


if __name__ == '__main__':
    BUNDLED.write_text(json.dumps(make(), ensure_ascii=False)+'\n')
