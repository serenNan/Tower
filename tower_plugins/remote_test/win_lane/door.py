"""送测试之前先看一眼 Windows：分担开关开着没、内存还够不够。不够就留在本机，那台电脑上还有语音助手和用户自己的软件。

那边的 Linux 封顶 4G，几个会话同时送也是一起用这 4G：空闲加上它已占的有 4.5G，就算它涨满也还剩半个 G。
只送一份、它又闲着时，实测只涨到约 2G，有 3G 就送。
"""
import json
import subprocess

from tower_app.remote_test.memory import ASK, IDLE, parse

CONNECT = 6  # 连不上几秒就算了
NEED, NEED_ONE, NEED_NOW = 4.5, 3, 1  # G：平时要多少；只送一份且 Linux 闲着时要多少；不管哪种，眼下至少要空着多少
SWITCH = (r'type D:\Tools\AI-Tools\remote_test\policy.json & powershell -NoProfile -NonInteractive -Command '
          f'"{ASK}"')


class Unavailable(RuntimeError):
    """这次用不了 Windows，回本机。"""


class NotNow(Unavailable):
    """连得上，只是眼下不送：问一下一秒左右，不记着，情况一变下一份就送。"""


class SwitchedOff(NotNow):
    """分担开关关着。"""


class TooFull(NotNow):
    """那边内存不够。"""


def look(command, jobs):
    """command 是连过去跑 SWITCH 的命令，jobs 是要送几份；不该送就抛出原因。不会叫醒那边的 Linux。"""
    try:
        done = subprocess.run(command, capture_output=True, timeout=CONNECT * 2)
        said, lost = done.stdout, done.returncode == 255
    except subprocess.TimeoutExpired as exc:
        said, lost = exc.stdout or b'', True  # 开关先答、内存后答，卡在后一半时开关还是认得出来
    said = said.decode('utf-8', 'replace')
    try:
        policy, end = json.JSONDecoder().raw_decode(said)
        enabled = policy['enabled']
    except (ValueError, KeyError, TypeError) as exc:
        raise Unavailable('连不上 Windows' if lost else '读不到分担开关') from exc
    if enabled is not True:
        raise SwitchedOff('分担开关没开')
    try:
        free, linux = parse(said[end:])
    except ValueError as exc:
        raise Unavailable('读不到 Windows 还剩多少内存') from exc
    if free < NEED_NOW or free + linux < (NEED_ONE if jobs == 1 and linux < IDLE else NEED):
        raise TooFull(f'Windows 只剩 {free:.1f}G 内存，再送怕挤满')
