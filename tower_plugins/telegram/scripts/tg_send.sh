#!/bin/sh
# 给用户 Telegram 发文件/图。插件 reply(files=) 走代理必超时，这里 curl 直调 Bot API。
# 用法: tg_send.sh <文件路径> [caption] [reply_to_message_id]
# token 只从 .env 读进环境，绝不打印。发成功额外推 Bark（2026-09-13 用户定：TG 每条
# 都推），标题「总管」，正文是 caption；tg_bark.py 恒不抛异常，失败不影响发送结果。
set -eu
set -a; . "$HOME/.claude/channels/telegram/.env"; set +a
f=$1; cap=${2:-}; rt=${3:-}
DIR=$(cd "$(dirname "$0")" && pwd)
# 私聊号读本地配置（.local/tower.env）；缺失直接报错退出，不发请求
TOWER_ROOT=$(cd "$DIR/../../.." && pwd)
SCRIPTS_DIR="$TOWER_ROOT/skills/central-hub/scripts"
. "$SCRIPTS_DIR/tower_env.sh"
CHAT_ID=$(tower_cfg_require TELEGRAM_CHAT_ID) || exit 2
case "$f" in
  *.png|*.jpg|*.jpeg|*.webp) m=sendPhoto; field=photo ;;
  *) m=sendDocument; field=document ;;
esac
RESP=$(curl -s --max-time 180 -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/$m" \
  -F chat_id="$CHAT_ID" ${rt:+-F reply_to_message_id="$rt"} \
  -F "caption=$cap" -F "$field=@$f")
OK=$(printf '%s' "$RESP" | python3 -c 'import json,sys;d=json.load(sys.stdin);print("1" if d.get("ok") else "0")')
printf '%s' "$RESP" | python3 -c 'import json,sys;d=json.load(sys.stdin);print("sent" if d.get("ok") else d.get("description",d))'
if [ "$OK" = "1" ]; then
  python3 "$SCRIPTS_DIR/tg_bark.py" "总管" "${cap:-$f}" >/dev/null 2>&1 || true
fi
