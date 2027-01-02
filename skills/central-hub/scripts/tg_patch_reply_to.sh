#!/usr/bin/env bash
# 旧路径转接：实际实现在 tower_plugins/telegram/scripts/tg_patch_reply_to.sh；插件文件夹不在时安静退 0。
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
TARGET="$REPO/tower_plugins/telegram/scripts/tg_patch_reply_to.sh"
[ -f "$TARGET" ] || exit 0
exec bash "$TARGET" "$@"
