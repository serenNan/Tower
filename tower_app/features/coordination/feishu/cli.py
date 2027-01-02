"""旧路径转接：支持 `python3 -m tower_app.features.coordination.feishu.cli ...`；插件关着或不在时说明一句并退 1。"""
import sys

try:
    import tower_plugins.feishu_chat.cli as _real
except ModuleNotFoundError as exc:
    if exc.name not in ("tower_plugins", "tower_plugins.feishu_chat", "tower_plugins.feishu_chat.cli"):
        raise
    _real = None
else:
    if __name__ != "__main__":
        sys.modules[__name__] = _real

if __name__ == "__main__":
    from tower_app.features.web.core import mirror_features
    if _real is None or not mirror_features.enabled("feishu_chat"):
        raise SystemExit("飞书消息插件没打开，什么都没做")
    raise SystemExit(_real.main())
