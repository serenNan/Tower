#!/bin/bash
# Build the actual Tower target with the Chromium integration in an isolated output directory.
set -euo pipefail
sdk=${1:?provide the extracted CEF SDK}
out=${2:?provide the pilot build directory}
src=$(cd "$(dirname "$0")" && pwd)
cd "$src/.."
bash "$src/build.sh" "$sdk" "$out"
clang++ -std=c++20 -fobjc-arc -fno-rtti -I "$sdk" -c "$src/TowerChromium.mm" -o "$out/TowerChromium.o"
xcodebuild -quiet -project TowerMirror.xcodeproj -scheme TowerMac -configuration Debug \
    -derivedDataPath "$out/TowerBuild" CODE_SIGNING_ALLOWED=NO \
    'SWIFT_ACTIVE_COMPILATION_CONDITIONS=$(inherited) TOWER_CHROMIUM' \
    "SWIFT_OBJC_BRIDGING_HEADER=$src/TowerChromium.h" \
    "OTHER_LDFLAGS=\$(inherited) \"$out/TowerChromium.o\" \"$out/build/libcef_dll_wrapper/libcef_dll_wrapper.a\" -lc++" build
# 用固定的 Apple Development 身份签名：临时 adhoc 签名每次构建 cdhash 都变，钥匙串 ACL 认不出，
# 每跑一次就弹一次授权。固定身份只需用户批准一次。
# 必须解析出真实身份：硬化运行时 + library validation 下，adhoc 签的框架/helper/dylib 会被主程序拒载。
identity=${TOWER_CODESIGN_IDENTITY:-$(security find-identity -v -p codesigning 2>/dev/null | awk -F'"' 'NR==1{print $2}')}
if [[ -z "$identity" ]]; then
    echo "找不到可用的 codesigning 身份；用 TOWER_CODESIGN_IDENTITY 指定，或先登录开发者账号。" >&2
    exit 1
fi
app="$out/Integrated/Tower.app"
mkdir -p "$out/Integrated"
ditto "$out/TowerBuild/Build/Products/Debug/Tower.app" "$app"
plist="$app/Contents/Info.plist"
/usr/libexec/PlistBuddy -c 'Set :CFBundleIdentifier dev.tower.chromium-integration' "$plist"
/usr/libexec/PlistBuddy -c 'Delete :NSPrincipalClass' "$plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c 'Add :NSPrincipalClass string TowerCEFApplication' "$plist"
mkdir -p "$app/Contents/Frameworks"
ditto "$out/Pilot.app/Contents/Frameworks/Chromium Embedded Framework.framework" "$app/Contents/Frameworks/Chromium Embedded Framework.framework"
for helper in "$out/Pilot.app/Contents/Frameworks/"Pilot\ Helper*.app; do
    name=$(basename "$helper" .app)
    target="Tower${name#Pilot}"
    bundle="$app/Contents/Frameworks/$target.app"
    ditto "$helper" "$bundle"
    mv "$bundle/Contents/MacOS/$name" "$bundle/Contents/MacOS/$target"
    plutil -replace CFBundleExecutable -string "$target" "$bundle/Contents/Info.plist"
    plutil -replace CFBundleName -string "$target" "$bundle/Contents/Info.plist"
    codesign --force --sign "$identity" --options runtime \
        --entitlements "$src/HelperJIT.entitlements" "$bundle"
done
# Debug 产物带 Tower.debug.dylib（预览注入用），它也必须同 Team 签名，否则主程序 dyld 加载被拒。
for dylib in "$app/Contents/MacOS/"*.dylib; do
    [[ -e "$dylib" ]] && codesign --force --sign "$identity" --options runtime "$dylib"
done
# Framework 内 Libraries/*.dylib 会被 helper dlopen，必须与主程序同 Team，否则 GPU 进程直接退出。
for dylib in "$app/Contents/Frameworks/Chromium Embedded Framework.framework/Libraries/"*.dylib; do
    [[ -e "$dylib" ]] && codesign --force --sign "$identity" --options runtime "$dylib"
done
# 先签内部 dylib 再签整个 framework bundle：反过来会把内层签名改掉。
codesign --force --sign "$identity" --options runtime "$app/Contents/Frameworks/Chromium Embedded Framework.framework"
# 框架与 helper 已是同一身份，主 app 最后签，entitlements 只落在主 app。
codesign --force --sign "$identity" --options runtime --entitlements TowerMac.entitlements "$app"
codesign --verify --deep --strict "$app"
