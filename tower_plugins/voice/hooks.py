"""语音前台给核心提供的钩子与后台启停。语音那套只在用到时才导入，不拖慢只来问一句的钩子进程。"""
import threading


def start():
    from tower_plugins.voice.talk import voice_held, voice_phone
    voice_phone.ensure()      # 重启前开着电话前台的，接着等来电
    voice_held.ensure()       # 重启前存着没送到的话，接着等


def stop():
    """关掉插件：不再接电话，Windows 那头让出显存，前台会话一起关。要问 herdr 和电话桥，放后台做。"""
    from tower_plugins.voice.talk import voice_held, voice_phone
    voice_held.stop()
    voice_phone.stop()
    threading.Thread(target=_close, daemon=True, name='voice-close').start()


def _close():
    from tower_app.features.web.core import fail_log
    from tower_plugins.voice.talk import log, voice_front_ctl, voice_hear, voice_phone
    try:
        voice_hear.drop()
        if voice_phone._off and voice_front_ctl.recorded_channel():      # 刚关又打开了就留着前台
            result = voice_front_ctl.stop_front()
            log('插件关掉，前台一起关', 0 if result.get('ok') else -1)
    except Exception:  # noqa: BLE001 后台线程，没人接
        fail_log.note()


def page_css():
    from tower_plugins.voice.ui.mirror_voice_size import PANEL_CSS
    return PANEL_CSS


def page_js():
    from tower_plugins.voice.ui import mirror_voice_mini, mirror_voice_size
    return mirror_voice_size.JS + mirror_voice_mini.LOADER


def page_head_end():
    from tower_plugins.voice.ui.mirror_voice_glide import HEAD
    return HEAD


def settings_panel():
    from tower_plugins.voice.ui.mirror_voice_size import PANEL
    return {"cat": "voice", "html": PANEL}


def chat_css():
    from tower_plugins.voice.ui.mirror_voice_said import CSS
    return CSS


def said(text):
    """会话里这条是不是语音替用户发的：是就给去掉记号的正文和标法。"""
    from tower_plugins.voice.ui import mirror_voice_said as said
    ours, rest = said.split(text)
    return {"text": rest, "sender": said.SENDER, "icon": said.ICON, "cls": "voice"} if ours else None


def viewed(data):
    from tower_plugins.voice.talk import voice_follow
    voice_follow.read(data["pane_id"])      # 看过这一轮结果就不再语音主动播报


def private(session_id):
    """语音前台的话只念给用户：带「确认执行吗」的句子送进上级会被当成指令。"""
    from tower_plugins.voice.talk import voice_front_ctl
    return voice_front_ctl.owns_session(session_id)
