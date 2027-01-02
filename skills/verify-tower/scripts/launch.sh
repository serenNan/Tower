#!/bin/sh
# 从当前仓库（含 worktree）在临时端口起一份隔离的 Tower 网页预览。
# 用法: sh skills/verify-tower/scripts/launch.sh [端口]
# 输出: RUN_PORT / RUN_ID / 证据目录；并把状态写进证据目录的 run.env（doctor/drive/teardown 都读它）
set -eu

PORT_DEFAULT=18792
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
cd "$ROOT"

PORT=${1:-$PORT_DEFAULT}
# 端口被别人占着就往后找一个空的，绝不抢 8792/18792 上已有进程
while :; do
  if ! lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then break; fi
  PORT=$((PORT + 1))
  if [ "$PORT" -gt 18899 ]; then echo "18792-18899 全被占用，手动指定端口" >&2; exit 1; fi
done

RUN_ID=$(date +%Y%m%d-%H%M%S)-$$
EVID=".local/verify/$RUN_ID"
mkdir -p "$EVID"
# 独立 CSRF 密钥：不读主仓库那把，避免预览拿到线上令牌
python3 -c "import secrets; print(secrets.token_hex(24))" > "$EVID/ipad-mirror.key"

# 记录线上 8792 的 pid，供 doctor 复核没被碰过
ONLINE_PID=$(lsof -nP -iTCP:8792 -sTCP:LISTEN -t 2>/dev/null | head -1 || true)
ONLINE_PID=${ONLINE_PID:-none}

# 台账读的是「本仓库」的 .local/tasks.json；worktree 里那份不存在，台账页会直接报读不到。
# 复制主仓库那份过来当只读快照：既能真看台账，又不会因为演练改标题动到真台账。
# 预览下 /ledger/title 仍会真的写台账（title 写入按 TOWER_TASKS_FILE），改的就是这份快照。
MAIN_ROOT=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null | xargs dirname 2>/dev/null || true)
if [ -z "$MAIN_ROOT" ] || [ ! -d "$MAIN_ROOT" ]; then MAIN_ROOT=$ROOT; fi
# 不管在 worktree 还是主仓库根跑，都拷一份快照：演练标题只动快照，动不了真台账
if [ -f "$MAIN_ROOT/.local/tasks.json" ]; then
  cp "$MAIN_ROOT/.local/tasks.json" "$EVID/tasks.json"
  TASKS_FILE="$ROOT/$EVID/tasks.json"
else
  # 拷不到快照就不起：回退到真台账会让改标题演练真写主仓库
  echo "$MAIN_ROOT/.local/tasks.json 不存在，拷不到台账快照，不起预览" >&2
  exit 1
fi

TOWER_PREVIEW=1 \
TOWER_PREVIEW_SEND="${TOWER_PREVIEW_SEND:-real}" \
TOWER_MIRROR_KEY_FILE="$ROOT/$EVID/ipad-mirror.key" \
TOWER_TASKS_FILE="$TASKS_FILE" \
TOWER_SESSION_META_FILE="$ROOT/$EVID/session-meta.json" \
TOWER_TG_CHAT="" \
TOWER_PIN_CMD="" \
TOWER_MIRROR_TIMING="$ROOT/$EVID/mirror-timing.log" \
TOWER_DOCS_SEEN="$ROOT/$EVID/docs-seen.json" \
TOWER_DOCS_VERSIONS="${TOWER_DOCS_VERSIONS:-$ROOT/$EVID/docs-versions}" \
TOWER_PAGE_ASSETS_DIR="$ROOT/$EVID/page-assets" \
TOWER_SESSION_SEEN="${TOWER_SESSION_SEEN:-$ROOT/$EVID/session-seen.json}" \
TOWER_UI_PREFS="${TOWER_UI_PREFS:-$ROOT/$EVID/ui-prefs.json}" \
TOWER_VOICE_WINDOWS="" \
  nohup python3 skills/central-hub/scripts/mirror_server.py --port "$PORT" --bind 127.0.0.1 \
  > "$EVID/server.log" 2>&1 &
PID=$!

{
  echo "RUN_ID=$RUN_ID"
  echo "PORT=$PORT"
  echo "PID=$PID"
  echo "EVID=$EVID"
  echo "ROOT=$ROOT"
  echo "STARTED=$(date +%Y-%m-%dT%H:%M:%S)"
  echo "ONLINE_PID=$ONLINE_PID"
  echo "MAIN_ROOT=$MAIN_ROOT"
  echo "TASKS_FILE=$TASKS_FILE"
  echo "SESSION_META=$ROOT/$EVID/session-meta.json"
  echo "TG_CHAT_CLEARED=1"
  echo "PIN_CMD_CLEARED=1"
  echo "TIMING_LOG=$ROOT/$EVID/mirror-timing.log"
  echo "DOCS_SEEN=$ROOT/$EVID/docs-seen.json"
  echo "SESSION_SEEN=${TOWER_SESSION_SEEN:-$ROOT/$EVID/session-seen.json}"
} > "$EVID/run.env"

# 就绪判据：日志出现「镜像 http://127.0.0.1:<port>/」且 /s 返回 200，两样都要
i=0
while [ $i -lt 60 ]; do
  if grep -q "镜像 http://127.0.0.1:$PORT/" "$EVID/server.log" 2>/dev/null; then
    code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/s" || true)
    if [ "$code" = "200" ]; then
      echo "RUN_ID=$RUN_ID"
      echo "RUN_PORT=$PORT"
      echo "EVID=$ROOT/$EVID"
      echo "READY 镜像 http://127.0.0.1:$PORT/ (pid $PID)"
      exit 0
    fi
  fi
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "启动失败：进程已退出，日志尾部：" >&2
    tail -20 "$EVID/server.log" >&2
    exit 1
  fi
  i=$((i + 1))
  sleep 1
done
echo "启动超时：60 秒内没就绪，日志尾部：" >&2
tail -20 "$EVID/server.log" >&2
exit 1
