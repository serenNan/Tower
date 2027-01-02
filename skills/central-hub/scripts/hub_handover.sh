#!/usr/bin/env bash
# 旧路径转接：总管换代脚本已迁至 tower_plugins/handover/hub_handover.sh
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
TARGET="$REPO/tower_plugins/handover/hub_handover.sh"
if [ ! -f "$TARGET" ]; then
  exit 0
fi
exec bash "$TARGET" "$@"
