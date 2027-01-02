#!/usr/bin/env bash
# Idempotent patch: route Telegram forum-topic inbound messages straight to
# their mapped task pane via tg_topic_route.py, instead of the central hub.
# Plugin cache upgrades overwrite server.ts, so re-run this after any upgrade.
#
# Versioned marker: the route block is tagged `tower-tg-topics v3` (adds
# photo/document support — downloads the attachment into the inbox and hands
# route.py media_path/caption/media_kind so topics can receive images and
# files, not just text).
# --check only recognizes v3. Patching over an OLDER marker (has the generic
# `tower-tg-topics` tag but not `v3` — v1 or v2) first restores server.ts from
# server.ts.bak-tg-topics, then applies v3 fresh — so re-running this script
# after upgrading Tower always lands on the current patch, not a stale one
# stacked on top of the old block.
#
# Usage:
#   tg_patch_topics.sh [plugin_dir ...]
#   tg_patch_topics.sh --check [plugin_dir ...]   # 0 = already patched (v3), 1 = not
#   tg_patch_topics.sh --revert [plugin_dir ...]  # restore from backup
#   (no args) -> patches every ~/.claude/plugins/cache/claude-plugins-official/telegram/*/ version dir
#
# --check also covers the Codex side: Codex 会话出站走 ~/.codex/hooks.json 的 Stop
# hook（`TOWER_CODEX_HOOKS` 环境变量可覆盖路径），patch/revert 不碰这个文件（Codex 自己
# 的 hooks.json 由用户/调度台手工挂，这里只巡检有没有挂对）。
set -euo pipefail

MARKER="tower-tg-topics"
MARKER_CUR="tower-tg-topics v3"
MODE="patch"
CODEX_HOOKS="${TOWER_CODEX_HOOKS:-$HOME/.codex/hooks.json}"

default_dirs() {
  local d
  for d in "$HOME"/.claude/plugins/cache/claude-plugins-official/telegram/*/; do
    [ -e "$d/server.ts" ] && echo "${d%/}"
  done
}

args=()
for a in "$@"; do
  case "$a" in
    --check) MODE="check" ;;
    --revert) MODE="revert" ;;
    *) args+=("$a") ;;
  esac
done

if [ "${#args[@]}" -gt 0 ]; then
  dirs=("${args[@]}")
else
  dirs=()
  while IFS= read -r d; do
    dirs+=("$d")
  done < <(default_dirs)
fi

if [ "${#dirs[@]}" -eq 0 ]; then
  echo "no telegram plugin dirs found" >&2
  exit 1
fi

ROUTE_PY="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)/skills/central-hub/scripts/tg_topic_route.py"

status=0

if [ "$MODE" = "check" ]; then
  if [ -f "$CODEX_HOOKS" ] && python3 - "$CODEX_HOOKS" <<'PYEOF'
import json, sys


def find_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from find_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from find_strings(v)


try:
    with open(sys.argv[1], encoding="utf-8") as f:
        data = json.load(f)
except Exception:
    sys.exit(1)

stop = None
if isinstance(data, dict):
    stop = data.get("Stop")
    if stop is None and isinstance(data.get("hooks"), dict):
        stop = data["hooks"].get("Stop")
if stop is None:
    sys.exit(1)

for s in find_strings(stop):
    if "tg_topic_push.py" in s and "--runtime" in s and "codex" in s:
        sys.exit(0)
sys.exit(1)
PYEOF
  then
    echo "codex hook: ok"
  else
    echo "codex hook: missing ($CODEX_HOOKS)"
    status=1
  fi
fi
for dir in "${dirs[@]}"; do
  f="$dir/server.ts"
  bak="$dir/server.ts.bak-tg-topics"

  if [ ! -f "$f" ]; then
    echo "skip (no server.ts): $dir" >&2
    continue
  fi

  if [ "$MODE" = "check" ]; then
    if grep -q "$MARKER_CUR" "$f"; then
      echo "patched: $f"
    else
      echo "not patched: $f"
      status=1
    fi
    continue
  fi

  if [ "$MODE" = "revert" ]; then
    if [ ! -f "$bak" ]; then
      echo "no backup, nothing to revert: $f" >&2
      status=1
      continue
    fi
    cp "$bak" "$f"
    echo "reverted: $f"
    continue
  fi

  # MODE = patch
  if grep -q "$MARKER_CUR" "$f"; then
    echo "already patched: $f"
    continue
  fi

  if grep -q "$MARKER" "$f"; then
    # older (pre-v3) patch present: restore clean server.ts before re-patching,
    # otherwise the v3 anchors below won't match the already-modified file.
    if [ ! -f "$bak" ]; then
      echo "old patch found but no backup, refusing to upgrade blindly: $f" >&2
      status=1
      continue
    fi
    cp "$bak" "$f"
  else
    cp "$f" "$bak"
  fi

  python3 - "$f" "$ROUTE_PY" <<'PYEOF'
import sys

p, route_py = sys.argv[1], sys.argv[2]
s = open(p, encoding="utf-8").read()

marker_import = "import { execFileSync } from 'child_process'\n"
marker_notify = (
    "  // image_path goes in meta only — an in-content \"[image attached — read: PATH]\"\n"
    "  // annotation is forgeable by any allowlisted sender typing that string.\n"
    "  mcp.notification({\n"
)

if marker_import not in s or marker_notify not in s:
    print(f"FAILED (anchor not found, needs manual patch): {p}", file=sys.stderr)
    sys.exit(1)

import_add = "import { spawnSync } from 'child_process' // tower-tg-topics\n"

route_block = f"""
  // tower-tg-topics v3
  // Forum-topic messages route straight to their mapped task pane via a
  // python helper (testable, keeps cross-topic isolation out of this file).
  // Any failure to route a topic message fails CLOSED (never falls through
  // to the central-hub notification below) so one topic can never leak into
  // another agent's — or the hub's — context.
  //
  // Photo: downloadImage() already ran above (line ~980, before this block)
  // as part of the existing lazy-download-then-notify flow — reuse imagePath
  // as-is, don't download twice. Document: that flow has no eager download
  // (only an on-demand MCP `download_attachment` tool the agent can call
  // later), so this block downloads it eagerly using the same getFile/fetch/
  // write steps as that tool's handler, since topics have no agent turn to
  // call the tool from.
  const tgTopicThreadId = ctx.message?.message_thread_id
  const tgTopicIsTopicMsg = Boolean(ctx.message?.is_topic_message)
  if (tgTopicThreadId != null) {{
    let tgTopicHandled = false
    try {{
      let tgTopicMediaPath: string | undefined = downloadImage ? imagePath : undefined
      let tgTopicMediaKind: string | undefined = downloadImage ? 'photo' : undefined
      if (!tgTopicMediaPath && attachment?.kind === 'document') {{
        tgTopicMediaKind = 'document'
        try {{
          const tgTopicFile = await bot.api.getFile(attachment.file_id)
          if (tgTopicFile.file_path) {{
            const tgTopicUrl = `https://api.telegram.org/file/bot${{TOKEN}}/${{tgTopicFile.file_path}}`
            const tgTopicRes = await fetch(tgTopicUrl)
            if (!tgTopicRes.ok) throw new Error(`download failed: HTTP ${{tgTopicRes.status}}`)
            const tgTopicBuf = Buffer.from(await tgTopicRes.arrayBuffer())
            const tgTopicRawExt = tgTopicFile.file_path.includes('.') ? tgTopicFile.file_path.split('.').pop()! : 'bin'
            const tgTopicExt = tgTopicRawExt.replace(/[^a-zA-Z0-9]/g, '') || 'bin'
            const tgTopicUid = (tgTopicFile.file_unique_id ?? '').replace(/[^a-zA-Z0-9_-]/g, '') || 'dl'
            const tgTopicPath = join(INBOX_DIR, `${{Date.now()}}-${{tgTopicUid}}.${{tgTopicExt}}`)
            mkdirSync(INBOX_DIR, {{ recursive: true }})
            writeFileSync(tgTopicPath, tgTopicBuf)
            tgTopicMediaPath = tgTopicPath
          }}
        }} catch {{
          tgTopicMediaPath = undefined
        }}
      }}
      const tgTopicCaption = ctx.message.caption ?? ''
      const tgTopicHasMedia = Boolean(attachment) || Boolean(downloadImage)
      const tgTopicInput = JSON.stringify({{
        chat_id: ctx.chat!.id,
        thread_id: tgTopicThreadId,
        is_topic_message: tgTopicIsTopicMsg,
        text: tgTopicHasMedia ? tgTopicCaption : text,
        has_media: tgTopicHasMedia,
        message_id: msgId,
        media_path: tgTopicMediaPath ?? null,
        caption: tgTopicCaption,
        media_kind: tgTopicMediaKind ?? null,
      }})
      const tgTopicResult = spawnSync('python3', [{route_py!r}], {{
        input: tgTopicInput,
        encoding: 'utf-8',
        timeout: 8000,
      }})
      if (!tgTopicResult.error && tgTopicResult.status === 0 && tgTopicResult.stdout) {{
        const tgTopicDecision = JSON.parse(tgTopicResult.stdout.trim()) as {{
          action: 'hub' | 'direct' | 'reject'
          reaction?: string | null
          notice?: string | null
        }}
        if (tgTopicDecision.action !== 'hub') {{
          tgTopicHandled = true
          if (tgTopicDecision.reaction && msgId != null) {{
            void bot.api.setMessageReaction(chat_id, msgId, [
              {{ type: 'emoji', emoji: tgTopicDecision.reaction as ReactionTypeEmoji['emoji'] }},
            ]).catch(() => {{}})
          }}
          if (tgTopicDecision.action === 'reject' && tgTopicDecision.notice) {{
            void bot.api.sendMessage(chat_id, tgTopicDecision.notice, {{
              message_thread_id: tgTopicThreadId,
            }}).catch(() => {{}})
          }}
        }}
      }} else if (tgTopicIsTopicMsg) {{
        // helper missing/broken: fail closed for topic messages instead of
        // leaking their content into the central-hub notification below
        tgTopicHandled = true
      }}
    }} catch {{
      if (tgTopicIsTopicMsg) tgTopicHandled = true
    }}
    if (tgTopicHandled) return
  }}
  // tower-tg-topics-end

"""

s = s.replace(marker_import, marker_import + import_add, 1)
s = s.replace(marker_notify, route_block + marker_notify, 1)

open(p, "w", encoding="utf-8").write(s)
PYEOF

  echo "patched: $f"
done

exit $status
