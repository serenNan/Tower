#!/bin/sh
# tg_board_tick.sh — 供 launchd 每分钟调一次：① 先刷看板（用户每分钟要看的，优先级高），
# ② 再跑上下文守卫 hub_ctx_guard.py（兜底功能，慢一点无所谓，失败也不影响看板/整体状态）。
# 看板本身内容不变 tg_board.sh 内部会自己跳过、不调用任何 API，见该脚本头部说明。
# 用法: sh tg_board_tick.sh（无参数；launchd 用 StartInterval=60 定时调用）
# 日志：整条命令的 stdout+stderr 逐行加时间戳后追加到 .local/tg-board.log；每次跑完
# 把日志截到最近 500 行（tail -500 写临时文件再 mv 回去，防止无限增长）。
# 看板那两步任一环失败（hub_board.py 出错，或 tg_board.sh 发送失败）本脚本以非 0 退出——
# 不用 `set -o pipefail`（/bin/sh 在不同系统上是否支持不保证），改用「先落临时文件、
# 分别检查各自退出码」的写法，纯 POSIX sh 都可靠。
# 守卫单独判：它非 0 退出只往日志多记一行，绝不改 status——守卫挂了不该让 launchd
# 认为整个 tick 失败，也不该拖累看板刷新。
# HUB_BOARD_PY / TG_BOARD_SH / HUB_CTX_GUARD_PY 可覆盖三个子脚本路径，TG_BOARD_LOG 可
# 覆盖日志路径（测试注入假脚本/隔离日志用，跟 tg_board.sh 的 TG_BOARD_STATE 同一套约定）。
set -eu

REPO=$(cd "$(dirname "$0")/../../.." && pwd)
LOG=${TG_BOARD_LOG:-"$REPO/.local/tg-board.log"}
HUB_BOARD_PY=${HUB_BOARD_PY:-"$REPO/skills/central-hub/scripts/hub_board.py"}
TG_BOARD_SH=${TG_BOARD_SH:-"$REPO/skills/central-hub/scripts/tg_board.sh"}
HUB_CTX_GUARD_PY=${HUB_CTX_GUARD_PY:-"$REPO/skills/central-hub/scripts/hub_ctx_guard.py"}

mkdir -p "$(dirname "$LOG")"

BOARD_OUT=$(mktemp)
RUN_ERR=$(mktemp)
trap 'rm -f "$BOARD_OUT" "$RUN_ERR"' EXIT

status=0
if python3 "$HUB_BOARD_PY" >"$BOARD_OUT" 2>>"$RUN_ERR"; then
  if ! sh "$TG_BOARD_SH" <"$BOARD_OUT" >>"$RUN_ERR" 2>&1; then
    status=1
  fi
else
  status=1
fi

# ② 上下文守卫：紧跟在看板之后跑，独立判失败，绝不影响上面算出来的 status。
if ! python3 "$HUB_CTX_GUARD_PY" >>"$RUN_ERR" 2>&1; then
  echo "hub_ctx_guard 非 0 退出（已忽略，不影响 tick 整体状态）" >>"$RUN_ERR"
fi

# 逐行加时间戳追加进日志（无输出也不报错，避免空 read 报错终止脚本）。
if [ -s "$RUN_ERR" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$line" >>"$LOG"
  done <"$RUN_ERR"
fi

# 截到最近 500 行：写临时文件再 mv 回去，避免同一文件边读边写。
if [ -f "$LOG" ]; then
  TRIMMED=$(mktemp "${LOG}.XXXXXX")
  tail -500 "$LOG" >"$TRIMMED"
  mv "$TRIMMED" "$LOG"
fi

exit "$status"
