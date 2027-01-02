#!/bin/sh
# 卸载 tg_board_tick.sh 的 launchd 定时任务（label com.tower.tg-board）。
# 用法: sh uninstall_board_launchd.sh
# 先 bootout（本来就没加载不算失败），再删掉 ~/Library/LaunchAgents/ 里的 plist。
set -eu

LABEL="com.tower.tg-board"
PLIST_DST="$HOME/Library/LaunchAgents/${LABEL}.plist"

launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true

if [ -f "$PLIST_DST" ]; then
  rm -f "$PLIST_DST"
  echo "已删除 $PLIST_DST"
else
  echo "$PLIST_DST 不存在，跳过删除"
fi

echo "已卸载 $LABEL"
