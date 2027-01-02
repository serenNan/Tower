"""旧路径转接：setup_cli 已迁至 tower_app/features/sessions/setup/setup_cli.py。"""
from tower_app.features.sessions.setup.setup_cli import *  # noqa: F401,F403
from tower_app.features.sessions.setup.setup_cli import main

if __name__ == "__main__":
    raise SystemExit(main())
