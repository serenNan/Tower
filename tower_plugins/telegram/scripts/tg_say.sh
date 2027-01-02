#!/bin/sh
# 把文字用 macOS say（Tingting）念成语音，转 ogg/opus 后走 Bot API sendVoice 发给用户（显示成语音条）。
# 用法: tg_say.sh "<文字>" [reply_to_message_id]
# TG_DRY_RUN=1 时不发，只把 ogg 留在仓库 .local/voice-test/ 并打印路径。
# token 只从 .env 读进环境，绝不打印。
set -eu
txt=$1; rt=${2:-}
if [ "${TG_DRY_RUN:-0}" != 1 ]; then
  # 私聊号读本地配置（.local/tower.env）；缺失直接报错退出，不合成语音
  set -a; . "$HOME/.claude/channels/telegram/.env"; set +a
  DIR=$(cd "$(dirname "$0")" && pwd)
  TOWER_ROOT=$(cd "$DIR/../../.." && pwd)
  . "$TOWER_ROOT/skills/central-hub/scripts/tower_env.sh"
  CHAT_ID=$(tower_cfg_require TELEGRAM_CHAT_ID) || exit 2
fi
tmp=$(mktemp -d "${TMPDIR:-/tmp}/tgsay.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
say -v Tingting -o "$tmp/v.aiff" "$txt"
ffmpeg -loglevel error -y -i "$tmp/v.aiff" -c:a libopus -b:a 32k -ac 1 -ar 48000 "$tmp/v.ogg"
if [ "${TG_DRY_RUN:-0}" = 1 ]; then
  d=$(cd "$(dirname "$0")/../../.." && pwd)/.local/voice-test
  mkdir -p "$d"; out=$d/$(date +%Y%m%d-%H%M%S).ogg
  mv "$tmp/v.ogg" "$out"; echo "$out"; exit 0
fi
curl -s --max-time 180 -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendVoice" \
  -F chat_id="$CHAT_ID" ${rt:+-F reply_to_message_id="$rt"} \
  -F "voice=@$tmp/v.ogg" \
  | python3 -c 'import json,sys;d=json.load(sys.stdin);print("sent" if d.get("ok") else d.get("description",d))'
