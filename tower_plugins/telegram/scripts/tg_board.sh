#!/bin/sh
# 发送/刷新/置顶 Telegram 看板消息。看板文本从 stdin 读。
# 用法: python3 hub_board.py | sh tg_board.sh
# 刷新时先删旧消息再发新的并置顶（而非编辑），避免置顶消息永远沉在聊天记录深处翻不回来。
# 状态文件 .local/tg-board.json 存 chat_id/message_id/last_hash；可用 TG_BOARD_STATE 覆盖路径（测试隔离用）。
# 读兼容 hash/last_hash 两个键名（hash 优先），写只写 last_hash（跟线上手工建的文件对齐）。
# curl 可用 CURL= 覆盖路径（测试注入假 curl，绝不真打 Bot API）。
# token 只从 .env 读进环境，绝不打印。
set -eu

REPO=$(cd "$(dirname "$0")/../../.." && pwd)
STATE=${TG_BOARD_STATE:-"$REPO/.local/tg-board.json"}
CURL=${CURL:-curl}

set -a; . "$HOME/.claude/channels/telegram/.env"; set +a
# 私聊号读本地配置（.local/tower.env，见 tower_env.sh）；状态文件里有 chat_id 时优先用它。
TOWER_ROOT=$REPO
. "$REPO/skills/central-hub/scripts/tower_env.sh"

TEXT=$(cat)
HASH=$(printf '%s' "$TEXT" | shasum -a 256 | cut -d' ' -f1)

if [ -f "$STATE" ]; then
  STATE_JSON=$(cat "$STATE")
else
  STATE_JSON='{}'
fi

# 打印: old_hash \t message_id \t state_chat_id
STATE_FIELDS=$(printf '%s' "$STATE_JSON" | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    d = {}
print("{}\t{}\t{}".format(d.get("hash") or d.get("last_hash") or "", d.get("message_id") or "", d.get("chat_id") or ""))
')
OLD_HASH=$(printf '%s' "$STATE_FIELDS" | cut -f1)
MESSAGE_ID=$(printf '%s' "$STATE_FIELDS" | cut -f2)
STATE_CHAT_ID=$(printf '%s' "$STATE_FIELDS" | cut -f3)

CHAT_ID=${STATE_CHAT_ID:-$(tower_cfg TELEGRAM_CHAT_ID)}

if [ "$HASH" = "$OLD_HASH" ]; then
  echo "看板文本未变，跳过（未调用 API）"
  exit 0
fi
[ -n "$CHAT_ID" ] || CHAT_ID=$(tower_cfg_require TELEGRAM_CHAT_ID) || exit 2

# 调 Telegram Bot API。参数: 方法名 [curl -d/--data-urlencode 参数...]
# 失败（curl 非 0）时打印明确错误并整体退出。
api_call() {
  method=$1; shift
  if ! RESP=$("$CURL" -s --max-time 60 -X POST \
      "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/${method}" "$@"); then
    echo "调用 Telegram ${method} 失败（curl 网络错误或超时）" >&2
    exit 1
  fi
}

# 解析响应，打印: ok(True/False) \t message_id \t chat_id \t description
parse_resp() {
  printf '%s' "$1" | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception as e:
    print("False\t\t\tTelegram 响应不是合法 JSON: {}".format(e))
    sys.exit(0)
result = d.get("result")
result = result if isinstance(result, dict) else {}
chat = result.get("chat")
chat = chat if isinstance(chat, dict) else {}
print("{}\t{}\t{}\t{}".format(
    bool(d.get("ok")),
    result.get("message_id", ""),
    chat.get("id", ""),
    d.get("description", ""),
))
'
}

check_ok() {
  # 参数: method 用于报错信息
  method=$1
  PARSED=$(parse_resp "$RESP")
  OK=$(printf '%s' "$PARSED" | cut -f1)
  RMSG_ID=$(printf '%s' "$PARSED" | cut -f2)
  RCHAT_ID=$(printf '%s' "$PARSED" | cut -f3)
  RDESC=$(printf '%s' "$PARSED" | cut -f4)
  if [ "$OK" != "True" ]; then
    echo "Telegram ${method} 失败: ${RDESC}" >&2
    exit 1
  fi
}

write_state() {
  # 参数: chat_id message_id hash
  mkdir -p "$(dirname "$STATE")"
  WS_CHAT_ID=$1 WS_MESSAGE_ID=$2 WS_HASH=$3 WS_STATE="$STATE" python3 -c '
import json, os

def as_int_or_str(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return v

data = {
    "chat_id": as_int_or_str(os.environ["WS_CHAT_ID"]),
    "message_id": as_int_or_str(os.environ["WS_MESSAGE_ID"]),
    "last_hash": os.environ["WS_HASH"],
}
with open(os.environ["WS_STATE"], "w") as f:
    json.dump(data, f)
    f.write("\n")
'
}

# 刷新场景：先取消旧消息置顶，再删旧看板消息——避免 deleteMessage 删不掉时
# 旧消息仍挂在置顶里、越积越多。两步都失败一律忽略（消息可能已被手删、取消置顶、
# 或超出 Bot 可操作时限），不检查返回、不因此退出，照常往下发新消息。
if [ -n "$MESSAGE_ID" ]; then
  "$CURL" -s --max-time 60 -X POST \
    "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/unpinChatMessage" \
    -d chat_id="$CHAT_ID" -d message_id="$MESSAGE_ID" >/dev/null 2>&1 || true
  "$CURL" -s --max-time 60 -X POST \
    "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/deleteMessage" \
    -d chat_id="$CHAT_ID" -d message_id="$MESSAGE_ID" >/dev/null 2>&1 || true
fi

# sendMessage 新看板
api_call sendMessage \
  -d chat_id="$CHAT_ID" \
  -d parse_mode="MarkdownV2" \
  -d disable_notification="true" \
  --data-urlencode text="$TEXT"
check_ok sendMessage
NEW_MESSAGE_ID=$RMSG_ID
NEW_CHAT_ID=$RCHAT_ID

# 新消息已经发出去了：立刻落盘状态文件（hash 先写空串，不是这次文本的 hash），
# 哪怕接下来置顶失败，下次刷新也认得这条 message_id、能把它删掉而不留孤儿看板；
# hash 留空还保证：置顶没真正成功前，同文本再刷新一次不会被 :41 的「文本未变」
# 误判跳过而永远补不上置顶。
write_state "$NEW_CHAT_ID" "$NEW_MESSAGE_ID" ""

# pinChatMessage 置顶新消息。这一步失败也要 exit 非 0（错误可见），状态已经写过
# message_id 了，不回滚；置顶真正成功后才把 hash 补写回状态文件。
api_call pinChatMessage \
  -d chat_id="$NEW_CHAT_ID" \
  -d message_id="$NEW_MESSAGE_ID" \
  -d disable_notification="true"
check_ok pinChatMessage
write_state "$NEW_CHAT_ID" "$NEW_MESSAGE_ID" "$HASH"

echo "已发送并置顶看板消息 (message_id=$NEW_MESSAGE_ID)"
