"""mirror_rewind_adapters.py — rewind 的 runtime 分派：全部经 sessions/ai.py 问各家接入插件。
未支持的 runtime 返回可读原因，绝不回落到任何一家的读屏解析。
"""
import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_act as mirror_act

CAPS = {}
NO_CAPS = {"interrupt": False, "history": False, "restore": False}


def runtime_of(pane):
    """pane -> runtime 名；未知 runtime 原样返回，交给 caps() 判成不支持。"""
    return ((pane or {}).get("agent") or "").strip() or "unknown"


def caps(runtime):
    if ai.can(runtime, "rewind_open"):
        return {"interrupt": not ai.no_stop(runtime), "history": True, "restore": True}
    return dict(CAPS.get(runtime, NO_CAPS))


def _unsupported(pane):
    rt = runtime_of(pane)
    if ai.lost(pane):
        return 409, f"{ai.no_stop(pane)}（{rt} 暂不支持 rewind）"
    return 409, f"此 runtime（{rt}）暂不支持 rewind，请到终端操作"


class PluginAdapter:
    """接入插件写了 rewind_open / rewind_pick / rewind_cancel 就能回退。"""

    def _ask(self, pane, what, *args):
        try:
            return ai.call(pane, what, pane, *args)
        except ImportError:  # 原因已记下
            return 409, "这个工具的回退部分坏了，请在终端操作，原因见「设置 → AI 工具」"

    def open(self, pane):
        return self._ask(pane, "rewind_open")

    def pick(self, pane, key):
        return self._ask(pane, "rewind_pick", key)

    def act(self, pane, key):
        return self._ask(pane, "rewind_act" if ai.can(pane, "rewind_act") else "rewind_pick", key)

    def cancel(self, pane):
        return self._ask(pane, "rewind_cancel")


_IMPL = {}
_PLUGIN = PluginAdapter()


def _adapter(pane):
    return _PLUGIN if ai.can(pane, "rewind_open") else _IMPL.get(runtime_of(pane))


def open_menu(pane):
    if not pane:
        return 404, "找不到这个会话"
    a = _adapter(pane)
    return a.open(pane) if a else _unsupported(pane)


def pick(pane, key):
    if not pane:
        return 404, "找不到这个会话"
    a = _adapter(pane)
    return a.pick(pane, key) if a else _unsupported(pane)


def act(pane, key):
    if not pane:
        return 404, "找不到这个会话"
    a = _adapter(pane)
    return a.act(pane, key) if a else _unsupported(pane)


def cancel(pane):
    if not pane:
        return 404, "找不到这个会话"
    a = _adapter(pane)
    return a.cancel(pane) if a else _unsupported(pane)


def interrupt(pane):
    """单 Esc 打断：复用现有 stop 后端；不支持的 runtime 明确拒绝，不发键。"""
    if not pane:
        return 404, "找不到这个会话"
    if not caps(runtime_of(pane))["interrupt"]:
        return _unsupported(pane)
    return mirror_act.stop(pane)
