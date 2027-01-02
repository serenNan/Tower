"""旧入口转接：python3 -m tower_app.remote_test -> tower_plugins.remote_test.remote_test。"""
import importlib
import sys

try:
    _mod = importlib.import_module("tower_plugins.remote_test.remote_test.__main__")
except ModuleNotFoundError as exc:
    if exc.name and ("tower_plugins.remote_test.remote_test.__main__" + ".").startswith(exc.name + "."):
        raise SystemExit("Windows 分担插件没装，什么都没做")
    raise

build_parser = _mod.build_parser
main = _mod.main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
