#!/bin/sh
# 安装 tg_board_tick.sh 为 launchd 定时任务（label com.tower.tg-board，每 60 秒跑一次）。
# 用法: sh install_board_launchd.sh
# 步骤：
#   ① 先验证（不真发 Telegram）：hub_board.py 能正常出板 + tg_board.sh 语法通过。
#      tg_board.sh 没有 dry-run 开关，且不属于本脚本地界，不为了 dry 去改它——
#      验证只做到「出板成功 + 语法通过」为止，绝不把板子喂给 tg_board.sh。
#   ② 验证通过（退出码 0）才继续：渲染 plist 模板（render_plist.py）到 ~/Library/LaunchAgents/
#   ③ launchctl bootstrap gui/$UID 加载
# 任一步失败都以非 0 退出并把原因打到 stderr。
set -eu

REPO=$(cd "$(dirname "$0")/../../.." && pwd)
LABEL="com.tower.tg-board"
PLIST_SRC="$REPO/skills/central-hub/templates/${LABEL}.plist"
PLIST_DST="$HOME/Library/LaunchAgents/${LABEL}.plist"

echo "== ① 验证 hub_board.py 能出板 ==" >&2
if ! python3 "$REPO/skills/central-hub/scripts/hub_board.py" >/dev/null; then
  echo "hub_board.py 跑失败，中止安装（未拷贝 plist、未 launchctl）" >&2
  exit 1
fi

echo "== ① 验证 tg_board.sh 语法 ==" >&2
if ! sh -n "$REPO/skills/central-hub/scripts/tg_board.sh"; then
  echo "tg_board.sh 语法检查未通过，中止安装" >&2
  exit 1
fi

echo "== ② 渲染 plist 到 $PLIST_DST ==" >&2
if [ ! -f "$PLIST_SRC" ]; then
  echo "plist 模板不存在: $PLIST_SRC" >&2
  exit 1
fi
mkdir -p "$(dirname "$PLIST_DST")"
if ! python3 "$REPO/skills/central-hub/scripts/render_plist.py" "$PLIST_SRC" -o "$PLIST_DST"; then
  echo "渲染 plist 失败: $PLIST_SRC -> $PLIST_DST" >&2
  exit 1
fi

echo "== ③ launchctl bootstrap gui/$(id -u) ==" >&2
if ! launchctl bootstrap "gui/$(id -u)" "$PLIST_DST"; then
  echo "launchctl bootstrap 失败（plist 已拷贝到 ${PLIST_DST}，可用 uninstall 脚本清理后重试）" >&2
  exit 1
fi

echo "已安装并加载 ${LABEL}（每 60 秒跑一次，日志见 $REPO/.local/tg-board.log 与 $REPO/.local/tg-board.launchd.log）"
