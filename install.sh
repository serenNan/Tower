#!/usr/bin/env bash
# 把本仓库的 skills/ 全部软链进 ~/.claude/skills/，让任何 Claude 会话都能触发。
set -e
cd "$(dirname "$0")"
mkdir -p "$HOME/.claude/skills"
for d in skills/*/; do
  name=$(basename "$d")
  DST="$HOME/.claude/skills/$name"
  [ -e "$DST" ] && [ ! -L "$DST" ] && { echo "已存在非软链 $DST，先手动处理"; exit 1; }
  ln -sfn "$PWD/skills/$name" "$DST"
  echo "已软链 $name → $DST"
done
echo "起塔台：./tower"
