#!/bin/bash
# 原生主题解析/信任判定的无窗口验证：不启动 App、不建窗口、不弹窗。
# 用法：bash Scripts/browser-theme-check/native-check.sh
set -o pipefail
cd "$(dirname "$0")/../.." || exit 1
D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
SRC=(Sources/Shared/MirrorThemeTrust.swift Sources/Mac/MacBrowserTheme.swift
     Sources/Shared/LinkPolicy.swift Sources/Shared/CopyMessage.swift)
swiftc -swift-version 5 -target arm64-apple-macos14.0 -o "$D/native" "${SRC[@]}" \
  Scripts/browser-theme-check/native-harness.swift 2>&1 | grep -v "^$" || true
[ -x "$D/native" ] || { echo "build failed"; exit 2; }
NO_COLOR=1 "$D/native"; rc=$?
echo "native-check exit=$rc"
exit $rc
