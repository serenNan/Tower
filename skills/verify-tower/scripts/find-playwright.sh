#!/bin/sh
# 找到本机可用的 Playwright，打印「playwright 包所在目录」（含 index.mjs 的那层）。
# 探测顺序：$PLAYWRIGHT_PKG > 仓库局部 node_modules > npx 缓存（版本新到旧）> 全局 node_modules；最后看 python 版。
# 找不到就退出 1，并把每个候选的失败原因打到 stderr。
set -u

candidates=""
[ -n "${PLAYWRIGHT_PKG:-}" ] && candidates="$PLAYWRIGHT_PKG
"
candidates="$candidates$PWD/node_modules/playwright
"
# npx 缓存里每个包一份，按版本号倒序
for d in $(ls -d "${HOME}"/.npm/_npx/*/node_modules 2>/dev/null); do
  [ -d "$d/playwright" ] && candidates="$candidates$d/playwright
"
done
candidates="$candidates/opt/homebrew/lib/node_modules/playwright
/usr/local/lib/node_modules/playwright
"

best=""
bestver=""
for c in $candidates; do
  [ -f "$c/index.mjs" ] || continue
  ver=$(node -e "process.stdout.write(require('$c/package.json').version)" 2>/dev/null) || continue
  if [ -z "$best" ] || [ "$(printf '%s\n%s\n' "$bestver" "$ver" | sort -V | tail -1)" = "$ver" ]; then
    best="$c"; bestver="$ver"
  fi
done

if [ -n "$best" ]; then
  echo "$best"
  echo "选中 playwright ${bestver}（${best}）" >&2
  exit 0
fi

# 退路：python 版 playwright（drive.mjs 用不了，但至少证明装了）
if python3 -c "import playwright" 2>/dev/null; then
  echo "只找到 python 版 playwright，没有 node 包；装一个：npm i -g playwright" >&2
else
  echo "本机没有任何 playwright：which playwright-cli 空、python 无模块、npx 缓存无包。" >&2
  echo "装一个再跑：npm i -g playwright && playwright install chromium" >&2
fi
exit 1
