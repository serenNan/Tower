#!/bin/bash
# 浏览器工具栏改造的无 UI 断言（不启动 App、不弹窗、不运行 XCTest 宿主）。
# 用法：cd ios/TowerMirror && bash Scripts/browser-toolbar-check/run.sh
set -o pipefail
cd "$(dirname "$0")/../.." || exit 1
D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
SRC=(Sources/Mac/MacBrowserControls.swift Sources/Mac/MacBrowserControls+Details.swift
     Sources/Mac/MacBrowserTabBar.swift Sources/Mac/MacBrowserBookmarks.swift Sources/Mac/MacSyncedBookmarks.swift
     Sources/Mac/MacBrowserSuggestions.swift Sources/Mac/MacBrowserLoginStatus.swift
     Sources/Shared/BrowserTabs.swift Sources/Shared/BrowserStore.swift Sources/Shared/TenantStore.swift
     Sources/Shared/BrowserBookmarkLayout.swift Sources/Shared/BrowserRefreshGate.swift Sources/Shared/BrowserURL.swift
     Sources/Mac/ChromeHistoryDiagnostics.swift Sources/Mac/ChromeHistoryReader.swift
     Sources/Mac/MacBrowserControls+Layout.swift Sources/Mac/MacBrowserControls+Address.swift Sources/Mac/MacBrowserControls+ExpandIcon.swift Sources/Mac/MacBrowserAddressCell.swift Sources/Mac/MacBrowserTheme.swift
     Sources/Shared/MirrorThemeTrust.swift Sources/Shared/CopyMessage.swift Sources/Shared/LinkPolicy.swift
     Sources/Shared/BrowserShortcut.swift)
swiftc -swift-version 5 -target arm64-apple-macos14.0 -o "$D/harness" "${SRC[@]}" Scripts/browser-toolbar-check/harness.swift || exit 1
NO_COLOR=1 "$D/harness"; rc=$?
echo "harness exit=$rc"
exit $rc
