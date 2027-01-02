"""旧路径转接（语音前台自己用的命令）：转到 tower_plugins.voice.talk.voice_dispatch；插件不在时说明并退出 1。"""
import importlib
import runpy
import sys

NAME = "tower_plugins.voice.talk.voice_dispatch"

try:
    _real = importlib.import_module(NAME) if __name__ != "__main__" else importlib.import_module("tower_plugins.voice.talk")
except ModuleNotFoundError as exc:
    if exc.name not in ("tower_plugins", "tower_plugins.voice", "tower_plugins.voice.talk", NAME):
        raise
    _real = None

if __name__ == "__main__":
    if _real is None:
        print("语音前台插件没装，什么都没做", file=sys.stderr)
        raise SystemExit(1)
    runpy.run_module(NAME, run_name="__main__", alter_sys=True)
elif _real is not None:
    sys.modules[__name__] = _real
