#!/bin/sh
# 卸载 iPad 只读镜像的 launchd 服务（label com.tower.ipad-mirror）；口令文件保留。
# 用法: sh uninstall_mirror_launchd.sh
set -eu

LABEL="com.tower.ipad-mirror"
PLIST_DST="$HOME/Library/LaunchAgents/${LABEL}.plist"

launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true

if [ -f "$PLIST_DST" ]; then
  rm -f "$PLIST_DST"
  echo "已删除 $PLIST_DST"
else
  echo "$PLIST_DST 不存在，跳过删除"
fi

echo "已卸载 $LABEL"
