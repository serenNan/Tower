#!/bin/bash
# 离屏渲染 4 张工具栏截图（dark/light × default/aura）：不启动正式 App、不激活窗口。
# 用法：cd ios/TowerMirror && bash Scripts/browser-theme-check/render.sh [输出目录]
set -o pipefail
cd "$(dirname "$0")/../.." || exit 1
OUT="${1:-${TMPDIR:-/tmp}/tower-toolbar-shots}"
mkdir -p "$OUT"
D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
SRC=(Sources/Mac/MacBrowserControls.swift Sources/Mac/MacBrowserControls+Details.swift
     Sources/Mac/MacBrowserAddressCell.swift Sources/Mac/MacBrowserControls+ExpandIcon.swift
     Sources/Mac/MacBrowserControls+Address.swift
     Sources/Mac/MacBrowserControls+Layout.swift Sources/Mac/MacBrowserTheme.swift
     Sources/Mac/MacBrowserTabBar.swift Sources/Mac/MacBrowserBookmarks.swift Sources/Mac/MacSyncedBookmarks.swift
     Sources/Mac/MacBrowserSuggestions.swift Sources/Mac/MacBrowserLoginStatus.swift
     Sources/Shared/MirrorThemeTrust.swift Sources/Shared/CopyMessage.swift Sources/Shared/LinkPolicy.swift
     Sources/Shared/BrowserTabs.swift Sources/Shared/BrowserStore.swift Sources/Shared/TenantStore.swift
     Sources/Shared/BrowserBookmarkLayout.swift Sources/Shared/BrowserRefreshGate.swift Sources/Shared/BrowserURL.swift
     Sources/Mac/ChromeHistoryDiagnostics.swift Sources/Mac/ChromeHistoryReader.swift)
swiftc -swift-version 5 -target arm64-apple-macos14.0 -O -o "$D/shot" "${SRC[@]}" \
  Scripts/browser-theme-check/screenshot.swift || exit 1
TOWER_SHOT_DIR="$OUT" NO_COLOR=1 "$D/shot"; rc=$?
for f in "$OUT"/toolbar-*.png; do [ -f "$f" ] && echo "$f $(sips -g pixelWidth -g pixelHeight "$f" | tail -2 | tr -d ' \n')"; done
echo "render exit=$rc"; exit $rc
