#!/bin/sh
# 卸载看板服务常驻（com.tower.board-server）。
launchctl bootout "gui/$(id -u)/com.tower.board-server" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/com.tower.board-server.plist"
echo "已卸载 com.tower.board-server"
