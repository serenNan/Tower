#!/bin/bash
# Build an isolated arm64 AppKit pilot against the official macOS minimal CEF SDK.
set -euo pipefail
sdk=${1:?provide extracted CEF SDK}
out=${2:?provide temporary build directory}
src=$(cd "$(dirname "$0")" && pwd)
cmake -S "$sdk" -B "$out/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$out/build" --target libcef_dll_wrapper -j 4
app="$out/Pilot.app"
frameworks="$app/Contents/Frameworks"
helper="$frameworks/Pilot Helper.app"
mkdir -p "$app/Contents/MacOS" "$helper/Contents/MacOS"
ditto "$sdk/Release/Chromium Embedded Framework.framework" "$frameworks/Chromium Embedded Framework.framework"
for name in "Pilot" "Pilot Helper"; do
    bundle="$app"
    identifier="dev.tower.chromium-pilot"
    source="SplitProbe.mm"
    if [[ "$name" == "Pilot Helper" ]]; then
        bundle="$helper"
        identifier="$identifier.helper"
        source="Helper.mm"
    fi
    plist="$bundle/Contents/Info.plist"
    plutil -create xml1 "$plist"
    for item in "CFBundleIdentifier:$identifier" "CFBundleName:$name" "CFBundleExecutable:$name" "CFBundlePackageType:APPL" "CFBundleVersion:1"; do
        plutil -insert "${item%%:*}" -string "${item#*:}" "$plist"
    done
    clang++ -std=c++20 -fobjc-arc -fno-rtti -I "$sdk" "$src/$source" \
        "$out/build/libcef_dll_wrapper/libcef_dll_wrapper.a" -framework Cocoa \
        -o "$bundle/Contents/MacOS/$name"
done
for role in Renderer GPU Plugin Alerts; do
    name="Pilot Helper ($role)"
    bundle="$frameworks/$name.app"
    mkdir -p "$bundle/Contents/MacOS"
    cp "$helper/Contents/MacOS/Pilot Helper" "$bundle/Contents/MacOS/$name"
    cp "$helper/Contents/Info.plist" "$bundle/Contents/Info.plist"
    plutil -replace CFBundleExecutable -string "$name" "$bundle/Contents/Info.plist"
    plutil -replace CFBundleName -string "$name" "$bundle/Contents/Info.plist"
    plutil -replace CFBundleIdentifier -string "dev.tower.chromium-pilot.helper.$role" "$bundle/Contents/Info.plist"
    codesign --force --sign - "$bundle"
done
codesign --force --sign - "$helper"
codesign --force --sign - "$frameworks/Chromium Embedded Framework.framework"
codesign --force --sign - "$app"
codesign --verify --deep "$app"
