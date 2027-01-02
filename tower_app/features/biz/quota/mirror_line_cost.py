"""旧路径转接：支持 `python3 -m tower_app.features.biz.quota.mirror_line_cost [小时数]`；插件关着或不在时说明一句。"""
import sys

try:
    import tower_plugins.quota.mirror_line_cost as _real
except ModuleNotFoundError as exc:
    if exc.name not in ("tower_plugins", "tower_plugins.quota", "tower_plugins.quota.mirror_line_cost"):
        raise
    _real = None
else:
    if __name__ != "__main__":
        sys.modules[__name__] = _real

if __name__ == "__main__":
    from tower_app.features.web.core import mirror_features
    if _real is None or not mirror_features.enabled("quota"):
        print("额度插件没打开，没有启动时长数据")
        raise SystemExit(0)
    raise SystemExit(_real.main())
