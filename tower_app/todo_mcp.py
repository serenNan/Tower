"""旧路径转接：tower-todo MCP 入口已搬到 tower_plugins/live_progress/todo_mcp.py。
插件文件夹不在时安静退 0；其他错误照抛。"""


def _load():
    try:
        from tower_plugins.live_progress import todo_mcp
        return todo_mcp
    except ModuleNotFoundError as error:
        if error.name in ("tower_plugins.live_progress", "tower_plugins.live_progress.todo_mcp"):
            return None
        raise


def main(argv=None):
    mod = _load()
    return 0 if mod is None else mod.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
