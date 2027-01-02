#!/bin/bash
# 主题注入脚本行为测试：node:vm 跑 WebScripts+Theme.swift 里的真实 JS，不启动 App。
# 用法：cd ios/TowerMirror && bash Scripts/browser-theme-check/run.sh
set -o pipefail
cd "$(dirname "$0")/../.." || exit 1
node --version >/dev/null 2>&1 || { echo "需要 node"; exit 2; }
node Scripts/browser-theme-check/theme-check.mjs
