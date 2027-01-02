#!/bin/sh
# 只读体检：这次预览实例值不值得驱动。不启动、不重启、不改任何状态。
# 用法: sh skills/verify-tower/scripts/doctor.sh <证据目录 或 直接读 .local/verify/<run>/>
set -eu

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
cd "$ROOT"

EVID=${1:?"用法: doctor.sh .local/verify/<运行号>"}
ENV="$EVID/run.env"
[ -f "$ENV" ] || { echo "FAIL 缺 ${ENV}（先跑 launch.sh）"; exit 1; }
. "$ENV"

fail=0
say() { printf '%s %s\n' "$1" "$2"; }

# 1 进程活着，且真的是我们记下的那个 pid
if kill -0 "$PID" 2>/dev/null; then
  say OK "进程 $PID 活着"
else
  say FAIL "进程 $PID 不在了（看 $EVID/server.log）"; fail=1
fi

# 2 端口监听者就是这个 pid（不是别的会话的镜像）
owner=$(lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -t 2>/dev/null | head -1 || true)
if [ "$owner" = "$PID" ]; then
  say OK "端口 $PORT 归本实例（pid ${PID}）"
else
  say FAIL "端口 $PORT 监听者是 '${owner:-无}'，期望 $PID"; fail=1
fi

# 3 页面能出 200，且是预览模式（不跑提醒/推送/停放后台线程）
if [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/s")" = "200" ]; then
  say OK "首页 200"
else
  say FAIL "首页不是 200"; fail=1
fi
if grep -q '预览模式' "$EVID/server.log" 2>/dev/null; then
  say OK "预览模式（后台线程已跳过）"
else
  say FAIL "不是预览模式：日志没有「预览模式」那行，别驱动"; fail=1
fi

# 4 写接口被预览闸拦住（没带令牌应当是 403，不带令牌能过就是没拦住）
code=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' "http://127.0.0.1:$PORT/todo" || true)
if [ "$code" = "403" ]; then
  say OK "写接口被拦（POST /todo -> 403）"
else
  say FAIL "写接口没拦住：POST /todo -> $code"; fail=1
fi

# 5 线上 8792 还是原来那个进程
now=$(lsof -nP -iTCP:8792 -sTCP:LISTEN -t 2>/dev/null | head -1 || true)
if [ "$ONLINE_PID" = "none" ]; then
  say SKIP "启动时线上 8792 没在跑"
elif [ "${now:-none}" = "$ONLINE_PID" ]; then
  say OK "线上 8792 未受影响（pid ${now}）"
else
  say FAIL "线上 8792 pid 变了：$ONLINE_PID -> ${now:-无}"; fail=1
fi

# 6 预览副本认自己是哪份代码
say INFO "版本 $(curl -s "http://127.0.0.1:$PORT/mirror/version" || echo '(取不到)')"

[ "$fail" -eq 0 ] && say PASS "可以驱动" || { say FAIL "别驱动，先修"; exit 1; }
