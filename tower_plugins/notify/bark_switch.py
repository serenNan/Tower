"""手机 Bark 推送的总开关和分类开关（设置 → 通知）。只记关掉的：没设过的、以后新加的来源都照常推；
文件没有或读不出来也按打开算，宁可多推不漏。每个往手机发的出口发送前都要问 allowed()，tests/test_bark_switch.py 守着。
每次都从文件看：每晚测试、部分插件是另外的进程，用户一改马上要生效。"""
import fcntl
import json
import os
from pathlib import Path

from tower_app.features.web.core import fail_log, mirror_features, mirror_plugins, safe_save

ALL = 'all'
KINDS = {  # 类别 -> (名称, 什么时候推)，顺序就是设置页的顺序
    'chat': ('会话', '有结果、等你拍板时。哪些会话要推，在会话的铃铛里选'),
    'tg': ('Telegram 消息', '发到 Telegram 的每条消息，手机再推一份'),
    **mirror_plugins.NOTIFY,
    'tunnel': ('看板外网地址', '地址变了、连不上'),
    'resident': ('常驻会话重启', '每天重启没做成时'),
}
PART = dict(mirror_plugins.NOTIFY_OWNER)
ALIAS = dict(mirror_plugins.NOTIFY_ALIAS)  # 插件新类别 -> 历史旧键名，保持用户升级前关掉的设置
SHOWN = [kind for kind in KINDS if PART.get(kind) not in mirror_features.disabled()]  # 设置里列哪些；没装、关掉的只是不列，存过的开关不动


def path():
    root = str(Path(__file__).resolve().parents[2]).split('/.claude/worktrees/')[0]  # 工作树里也用主仓库那份
    return Path(os.environ.get('TOWER_BARK_SWITCH') or f'{root}/.local/bark-switch.json')


def _names():
    """文件里记着的全部类别，含眼下没装的插件的。"""
    try:
        data = json.loads(path().read_bytes())
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        fail_log.note()
        return []
    names = data.get('off') if isinstance(data, dict) else None
    return [one for one in names if isinstance(one, str)] if isinstance(names, list) else []


def off():
    """-> 关掉的类别；ALL 是总开关。"""
    names = set(_names())
    return [kind for kind in (ALL, *KINDS) if kind in names or (ALIAS.get(kind) in names)]


def allowed(kind):
    return not {ALL, kind, ALIAS.get(kind)} & set(_names())   # 看文件原文：插件没装时名单里没有它，关过的仍算关


def set_on(kind, on):
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = ALIAS.get(kind)
        drop = {kind, old} if old else {kind}
        names = set(_names()) - drop if on else (set(_names()) - drop) | {kind}
        safe_save.write(target, json.dumps({'off': [one for one in (ALL, *KINDS) if one in names] + sorted(names - {ALL, *KINDS})}))
    print(f"[mirror] 手机通知「{'总开关' if kind == ALL else KINDS[kind][0]}」{'打开' if on else '关掉'}", flush=True)


def get():
    return json.dumps({'off': off()})


def post(data):
    """Host、Origin、CSRF 在 mirror_server 统一验证。"""
    if not isinstance(data, dict) or set(data) != {'kind', 'on'} or not isinstance(data['on'], bool) or data['kind'] not in (ALL, *KINDS):
        return 400, 'bad request'
    set_on(data['kind'], data['on'])
    return 200, get()
