"""插件都从这里导入：tower_plugins.<名字>。自带的放本目录，自己装的放 <主仓库>/.local/plugins/（可以是指向别处的链接），同名时用自己装的。"""
import os
from pathlib import Path


def folders():
    main = str(Path(__file__).resolve().parents[1]).split("/.claude/worktrees/")[0]  # 工作树里也用主仓库装的那些
    return [Path(os.environ.get("TOWER_PLUGINS_DIR") or f"{main}/.local/plugins"), Path(__file__).resolve().parent]


__path__ = [str(folder) for folder in folders()]
