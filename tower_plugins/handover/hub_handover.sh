#!/usr/bin/env bash
# 总管「换新会话」交接脚本。两个子命令，对应手工交接五步里的 ①②③：
#   --render   ①：读交接书模板 + 三段正文，渲染出正式交接书
#   --old-pane ②③：hub-pending.md 顶部插「交接中」一行，再 herdr 开新 tab 起新会话
# ④新会话按交接书 §0 自己接管、⑤旧会话确认后关旧 pane，都不在本脚本范围（人/新会话来做）。
set -euo pipefail

REPO=$(cd "$(dirname "$0")/../.." && pwd)
TEMPLATE="$REPO/skills/central-hub/templates/handover-template.md"
PENDING="$REPO/.local/hub-pending.md"

usage() {
  cat <<'EOF'
用法:
  hub_handover.sh --render --closed <file> --pending <file> --running <file> \
                   [--date YYYY-MM-DD] [--out <path>]
  hub_handover.sh --old-pane <pane-id> [--workspace w2V] [--name herdr-hub2] \
                   [--label 总管] [--handover <path>] [--dry-run]
EOF
}

# ---------- 子命令一：渲染交接书 ----------
render() {
  local closed="" pending_f="" running="" date_str="" out=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --closed) closed=$2; shift 2 ;;
      --pending) pending_f=$2; shift 2 ;;
      --running) running=$2; shift 2 ;;
      --date) date_str=$2; shift 2 ;;
      --out) out=$2; shift 2 ;;
      *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
    esac
  done
  if [ -z "$closed" ] || [ -z "$pending_f" ] || [ -z "$running" ]; then
    echo "错误: --closed --pending --running 三个内容文件都必须给" >&2
    usage >&2
    exit 2
  fi
  for f in "$closed" "$pending_f" "$running"; do
    [ -r "$f" ] || { echo "错误: 读不到文件 $f" >&2; exit 2; }
  done
  date_str=${date_str:-$(date +%F)}
  out=${out:-"$REPO/.local/handoff/hub-handover-$date_str.md"}
  mkdir -p "$(dirname "$out")"
  # 四个占位符字面替换（内容可能含 & | 反斜杠、多行），不能用 sed s///，交给 python3 逐字替换。
  python3 - "$TEMPLATE" "$closed" "$pending_f" "$running" "$date_str" "$out" <<'PY'
import sys
tpl_path, closed_path, pending_path, running_path, date_str, out_path = sys.argv[1:7]
tpl = open(tpl_path, encoding="utf-8").read()
closed = open(closed_path, encoding="utf-8").read().rstrip("\n")
pending = open(pending_path, encoding="utf-8").read().rstrip("\n")
running = open(running_path, encoding="utf-8").read().rstrip("\n")
out = (tpl.replace("{{DATE}}", date_str)
          .replace("{{CLOSED}}", closed)
          .replace("{{PENDING}}", pending)
          .replace("{{RUNNING}}", running))
open(out_path, "w", encoding="utf-8").write(out)
PY
  echo "$out"
}

# ---------- 子命令二：hub-pending 插队 + herdr 开新 tab ----------
old_pane() {
  local old_pane="" workspace="" name="herdr-hub2" label="总管" handover="" dry_run=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --old-pane) old_pane=$2; shift 2 ;;
      --workspace) workspace=$2; shift 2 ;;
      --name) name=$2; shift 2 ;;
      --label) label=$2; shift 2 ;;
      --handover) handover=$2; shift 2 ;;
      --dry-run) dry_run=1; shift ;;
      *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
    esac
  done
  [ -n "$old_pane" ] || { echo "错误: 必须给 --old-pane" >&2; usage >&2; exit 2; }
  # workspace 没显式给就按 label 找 Tower 那个——写死的 id 会随 herdr 重建而失效（实测 w2V 已不存在）
  if [ -z "$workspace" ]; then
    workspace=$(herdr workspace list 2>/dev/null \
      | jq -r '.result.workspaces[]|select(.label=="Tower")|.workspace_id' | head -1)
    [ -n "$workspace" ] || { echo "错误: 找不到 label 为 Tower 的 workspace，用 --workspace 显式指定" >&2; exit 2; }
  fi
  handover=${handover:-".local/handoff/hub-handover-$(date +%F).md"}
  if [ ! -r "$REPO/$handover" ] && [ ! -r "$handover" ]; then
    echo "错误: 交接书 $handover 不存在，先跑 --render 生成" >&2
    exit 2
  fi
  local stamp; stamp=$(date +%H:%M)
  local pending_line="# ⚠️ ${stamp} 交接中：旧会话 pane ${old_pane} → 新会话「${label}」。交接书 ${handover}（新会话先读全文）。"
  local prompt="Read 全文 ${handover}，然后按 §0 接管第一件事 逐条执行。做完后 SendMessage 给旧会话说「接管完成」。"
  if [ "$dry_run" -eq 1 ]; then
    echo "[dry-run] 会在 $PENDING 顶部插入:"
    echo "$pending_line"
    echo "[dry-run] herdr 命令:"
    echo "P=\$(herdr tab create --workspace $workspace --cwd \"$REPO\" --label \"$label\" | jq -r .result.root_pane.pane_id)"
    echo "sleep 4"
    echo "herdr agent start $name --kind claude --pane \"\$P\" -- --model sonnet --effort medium -n \"$label\""
    echo "herdr pane rename \"\$P\" \"$label\""
    echo "herdr agent prompt $name \"$prompt\""
    exit 0
  fi
  # ② hub-pending 顶部插一行「交接中」
  { printf '%s\n' "$pending_line"; cat "$PENDING" 2>/dev/null; } > "$PENDING.tmp"
  mv "$PENDING.tmp" "$PENDING"
  # ③ 开新 tab、起新会话（保留 --model sonnet --effort medium；显示名不带后缀）
  local P
  P=$(herdr tab create --workspace "$workspace" --cwd "$REPO" --label "$label" | jq -r .result.root_pane.pane_id)
  sleep 4
  herdr agent start "$name" --kind claude --pane "$P" -- --model sonnet --effort medium -n "$label"
  herdr pane rename "$P" "$label"
  herdr agent prompt "$name" "$prompt"
  echo "新 pane: $P"
  echo "新 agent: $name"
  echo "旧会话确认接管后执行： herdr pane close $old_pane"
}

# ---------- 分发 ----------
[ $# -gt 0 ] || { usage >&2; exit 2; }
case "$1" in
  --render) shift; render "$@" ;;
  --old-pane) old_pane "$@" ;;
  -h|--help) usage ;;
  *) echo "未知子命令: $1" >&2; usage >&2; exit 2 ;;
esac
