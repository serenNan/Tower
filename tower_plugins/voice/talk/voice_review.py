"""每隔几小时叫醒负责语音助手的会话，让它查这段时间的语音对话、给优化建议。

launchd（com.tower.voice-review）按点拉起，不挂在会话里：会话会换代，挂在里面的定时跟着没。
叫谁由 TOWER_VOICE_REVIEW_SESSION 定，没填就什么也不做；用户没说过话的时段不叫。
消息里只写时段，不带对话原文。没送到就推手机，下次连这段一起查。
记录：voice-assistant.log（步骤）、voice-review.json（查到哪了）。
"""
import json
import re
import subprocess
import time

from tower_app import local_config
from tower_app.features.web.core import fail_log, mirror_plugins, safe_save

from . import log, operation, voice_diary

KEY = 'TOWER_VOICE_REVIEW_SESSION'
FIRST_S = 6 * 3600                        # 头一次往回查多久
ASK = """定时检查：请查 {since} 之后到 {until} 的语音对话（用户说了 {count} 句），给出优化建议。
记录在 {folder}，一天一份，me 是用户、bot 是回答、news 是念的进展。
看这几样：听错的词、答非所问、该办没办、多问或漏问、答得慢、用户重说或追问「什么意思」的地方。
第一句先说最该改的是什么，再列最多三条建议，每条带发生的时间；上次提过还没改的只说一句。没发现问题就说没有，不凑数。
只查只提，不改规则和代码；用户拍了再动手。"""


def to_phone(text, title="Tower 语音复盘"):
    """返回是否真发出去了；跟每晚测试共用一个推送开关。"""
    return bool(mirror_plugins.tell("notify", {"kind": "nightly", "title": title, "body": text, "source": "voice_review", "sync": True}))


def _state():
    return voice_diary._folder().parent/'voice-review.json'


def _since(now):
    """上次查到哪；没有或坏了，就从几小时前算，并先记下来，免得这次没送到、下次起点往后挪漏一段。"""
    try:
        until = json.loads(_state().read_text(encoding='utf-8'))['until']
        time.strptime(until, '%Y-%m-%d %H:%M:%S')
        return until
    except (OSError, ValueError, KeyError, TypeError):
        since = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now-FIRST_S))
        _keep(since)
        return since


def _keep(until):
    safe_save.write(_state(), json.dumps(dict(until=until)))


def spoken(since, until):
    """这段时间用户说了几句。"""
    return sum(item.get('role') == 'me' and since < f'{day} {item.get("at")}' <= until
               for day in voice_diary.days() if since[:10] <= day <= until[:10] for item in voice_diary.read(day))


def find(name):
    """按名字找会话，编号前缀不算（换代后窗口号会变）；找不到或重名都不猜，返回空。"""
    try:
        out = subprocess.run(['herdr', 'agent', 'list'], capture_output=True, text=True, timeout=15)
        log('herdr agent list', out.returncode)
        panes = [one['pane_id'] for one in json.loads(out.stdout)['result']['agents']
                 if re.sub(r'^#\S+\s+', '', one.get('terminal_title_stripped') or '') == name]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        log('查对话：会话名单读不到 '+type(error).__name__, -1)
        return ''
    return panes[0] if len(panes) == 1 else ''


@operation
def main():
    name = local_config.get(KEY)
    if not name:
        return log('查对话：没设叫谁，不查', 0)
    now = time.time()
    since, until = _since(now), time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))
    count = spoken(since, until)
    if not count:
        return log('查对话：没有新说的话，不叫', 0)
    pane = find(name)
    text = ASK.format(since=since, until=until, count=count, folder=voice_diary._folder())
    sent, why = mirror_plugins.ask("peer.deliver", pane, '', '语音对话定时检查', text, default=(False, '消息插件未打开'), safe=True) if pane else (False, '找不到会话或重名')
    if sent:
        _keep(until)
        return log(f'查对话：已叫 {pane}，{count} 句', 0)
    told = to_phone(f'语音对话没人查：找不到「{name}」这个会话，或没送进去。下次一起查。', 'Tower 语音助手')
    log(f'查对话：没送到（{why[:200]}），'+('已推手机' if told else '手机也没推成')+'，下次连这段一起查', -1)


if __name__ == '__main__':
    fail_log.watch('语音对话定时检查')
    main()
