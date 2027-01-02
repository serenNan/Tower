#!/bin/sh
# 打包 Tower：build.sh mac（默认）| win。产物在 packaging/bin/。只管 mac 的两个可选：TOWER_LITE_SIGN=<签名证书名>，TOWER_LITE_ID=<程序标识，默认 com.tower.lite>。
# 本机有附加功能（见 own.sh）就带上；要打不带的，设 TOWER_PUBLIC=1。
set -eu
cd "$(dirname "$0")"
WAILS="$(command -v wails || echo "$(go env GOPATH)/bin/wails")"
tags=$(if [ -n "${TOWER_PUBLIC:-}" ]; then ./own.sh --off; else ./own.sh; fi)
echo "附加功能: ${tags:-不带}"
case "${1:-mac}" in
  mac)
    export MACOSX_DEPLOYMENT_TARGET=13.0
    "$WAILS" build -trimpath -skipbindings -tags "$tags" -platform darwin/arm64
    app="packaging/bin/Tower.app"
    # 换成以前那个 Tower 的标识，它存下的设置和系统权限就接着用
    if [ -n "${TOWER_LITE_ID:-}" ]; then /usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier $TOWER_LITE_ID" "$app/Contents/Info.plist"
      # 专用链接只给正式的包登记，测试包不抢
      for add in "CFBundleURLTypes array" "CFBundleURLTypes:0 dict" "CFBundleURLTypes:0:CFBundleURLName string $TOWER_LITE_ID" "CFBundleURLTypes:0:CFBundleURLSchemes array" "CFBundleURLTypes:0:CFBundleURLSchemes:0 string towermirror"; do
        /usr/libexec/PlistBuddy -c "Add :$add" "$app/Contents/Info.plist"
      done
    fi
    chromium/build.sh "$app" "${TOWER_LITE_SIGN:--}"
    # 不签的话每装一版，系统都要重新问一遍麦克风和通知权限
    codesign --force --sign "${TOWER_LITE_SIGN:--}" "$app" ;;
  win) exec "$WAILS" build -trimpath -skipbindings -tags "$tags" -platform windows/amd64 ;;
  *) echo "用法: build.sh [mac|win]" >&2; exit 2 ;;
esac
