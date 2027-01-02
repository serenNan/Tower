#!/bin/sh
# 关掉本次预览实例，保留证据。绝不按进程名杀，只杀 run.env 里记的 pid，且先核对它仍是本次端口的预览进程。
# 用法: sh skills/verify-tower/scripts/teardown.sh .local/verify/<运行号>
set -eu

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
cd "$ROOT"

EVID=${1:?"用法: teardown.sh .local/verify/<运行号>"}
ENV="$EVID/run.env"
[ -f "$ENV" ] || { echo "没有 ${ENV}，不知道要关什么，不猜"; exit 1; }
. "$ENV"

CMD=$(ps -p "$PID" -o command= 2>/dev/null || true)
case "$CMD" in
  *mirror_server.py*"--port $PORT"*) ;;
  "") ;;
  *) echo "pid $PID 已被别的进程复用（${CMD}），不杀"; PID="" ;;
esac

if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
  kill "$PID" 2>/dev/null || true
  i=0
  while kill -0 "$PID" 2>/dev/null && [ $i -lt 15 ]; do i=$((i + 1)); sleep 1; done
  if kill -0 "$PID" 2>/dev/null; then
    kill -9 "$PID" 2>/dev/null || true
    sleep 1
  fi
  echo "已关 pid $PID"
else
  echo "pid ${PID:-?} 早已不在或不属于本次预览"
fi

# 端口必须真的释放；仍被占就说明有别的东西在听，报出来
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "FAIL 端口 $PORT 仍被占："
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN
  exit 1
fi
echo "OK 端口 $PORT 已释放"

# 证据留着，别删
echo "证据保留在 $ROOT/$EVID"
ls -1 "$EVID" | sed 's/^/  /'
