"""旧路径转接：tower-task MCP 入口已搬到 tower_plugins/task_list/goal_mcp.py。
插件文件夹不在时安静退 0；其他错误照抛。"""
import sys


def _load():
    try:
        from tower_plugins.task_list import goal_mcp
        return goal_mcp
    except ModuleNotFoundError as error:
        if error.name in ("tower_plugins.task_list", "tower_plugins.task_list.goal_mcp"):
            return None
        raise


def main(argv=None):
    mod = _load()
    return 0 if mod is None else mod.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
