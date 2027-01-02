"""旧路径转接：后台实时进度写手入口已搬到 tower_plugins/live_progress/draft_run.py。
插件文件夹不在时安静退 0；其他错误照抛。"""
import sys


def _load():
    try:
        from tower_plugins.live_progress import draft_run
        return draft_run
    except ModuleNotFoundError as error:
        if error.name in ("tower_plugins.live_progress", "tower_plugins.live_progress.draft_run"):
            return None
        raise


def main(argv=None):
    mod = _load()
    if mod is None:
        return 0
    return mod.main(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
