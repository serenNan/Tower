#!/bin/sh
# 写好公网隧道 launchd 配置（label com.tower.cloudflared-tunnel）：只生成令牌文件和 plist，不加载；
# 加载命令打印在最后，由用户确认后自己跑（起隧道会把看板暴露到公网，须用户批）。
# 用法: sh install_tunnel_launchd.sh
set -eu

REPO=$(cd "$(dirname "$0")/../../.." && pwd)
LABEL="com.tower.cloudflared-tunnel"
PLIST_SRC="$REPO/skills/central-hub/templates/${LABEL}.plist"
PLIST_DST="$HOME/Library/LaunchAgents/${LABEL}.plist"

if [ ! -x /opt/homebrew/bin/cloudflared ]; then
  echo "缺 /opt/homebrew/bin/cloudflared（brew install cloudflared）" >&2
  exit 1
fi
python3 -m py_compile "$REPO/skills/central-hub/scripts/tunnel_watch.py"
(cd "$REPO" && python3 -m tower_app.features.web.core.mirror_tunnel_auth init)  # 令牌文件 .local/tunnel-token，已有不覆盖
mkdir -p "$(dirname "$PLIST_DST")"
python3 "$REPO/skills/central-hub/scripts/render_plist.py" "$PLIST_SRC" -o "$PLIST_DST"

echo "已写入 ${PLIST_DST}（未加载）"
echo "确认要开公网后加载: launchctl bootstrap gui/$(id -u) $PLIST_DST"
echo "新地址见 $REPO/.local/tunnel-url（变了会 Bark 推送）"
