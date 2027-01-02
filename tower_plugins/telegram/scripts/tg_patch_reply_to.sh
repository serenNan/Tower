#!/usr/bin/env bash
# Idempotent patch: add reply_to / reply_to_text to the Telegram plugin's
# inbound <channel> tag meta, so the agent can see which message was quoted.
# Plugin cache upgrades overwrite server.ts, so re-run this after any upgrade.
#
# Usage:
#   tg_patch_reply_to.sh [plugin_dir ...]
#   (no args) -> patches every ~/.claude/plugins/cache/claude-plugins-official/telegram/*/ version dir
set -euo pipefail

default_dirs() {
  local d
  for d in "$HOME"/.claude/plugins/cache/claude-plugins-official/telegram/*/; do
    [ -e "$d/server.ts" ] && echo "${d%/}"
  done
}

if [ "$#" -gt 0 ]; then
  dirs=("$@")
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

for dir in "${dirs[@]}"; do
  f="$dir/server.ts"
  if [ ! -f "$f" ]; then
    echo "skip (no server.ts): $dir" >&2
    continue
  fi

  if grep -q 'escapeXmlAttr' "$f"; then
    echo "already patched: $f"
    continue
  fi

  python3 - "$f" <<'PYEOF'
import sys

p = sys.argv[1]
s = open(p, encoding="utf-8").read()

marker_helper = "function safeName(s: string | undefined): string | undefined {\n  return s?.replace(/[<>\\[\\]\\r\\n;]/g, '_')\n}\n"
marker_body = "  const imagePath = downloadImage ? await downloadImage() : undefined\n"
marker_meta = "        ...(imagePath ? { image_path: imagePath } : {}),\n"

if marker_helper not in s or marker_body not in s or marker_meta not in s:
    print(f"FAILED (anchor not found, needs manual patch): {p}", file=sys.stderr)
    sys.exit(1)

helper_add = """
// reply_to_text is attacker-controlled (the quoted message's own text/caption) —
// it lands inside the <channel> tag as an attribute value, so XML metachars and
// newlines must be neutralized or the sender could break out of the attribute
// or forge additional tag attributes.
function escapeXmlAttr(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/[\\r\\n]+/g, ' ')
}
"""

body_add = """
  // reply_to / reply_to_text surface which message the sender quoted, so the
  // agent can tell "yes" apart when it replies to two different questions.
  const repliedTo = ctx.message?.reply_to_message
  const repliedToText = repliedTo ? (repliedTo.text ?? repliedTo.caption ?? '') : undefined
"""

meta_add = """        ...(repliedTo ? {
          reply_to: String(repliedTo.message_id),
          reply_to_text: escapeXmlAttr(repliedToText!.slice(0, 60)),
        } : {}),
"""

s = s.replace(marker_helper, marker_helper + helper_add, 1)
s = s.replace(marker_body, marker_body + body_add, 1)
s = s.replace(marker_meta, marker_meta + meta_add, 1)

open(p, "w", encoding="utf-8").write(s)
PYEOF

  echo "patched: $f"
done
