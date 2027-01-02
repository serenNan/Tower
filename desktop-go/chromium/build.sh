#!/bin/bash
# 把浏览器内核装进打好的 Tower.app：build.sh <Tower.app> <签名证书名，- 是临时签名>。平时由上一层的 build.sh 叫。
# 内核先找 ~/Library/Caches/tower-cef/ 里自己编的（能放 H.264 视频，见 build-cef.sh）；没有就下官方成品，只是部分视频放不了。
set -euo pipefail
app=${1:?给出 Tower.app 的位置} identity=${2:--}
here=$(cd "$(dirname "$0")" && pwd)
NAME="cef_binary_156.0.35+gee5e2fa+chromium-156.0.8078.149_macosarm64_minimal"
OWN_SHA256="594f6e746b2f64d52bea09a9161738067cb1200956395697669a62d9192e2179"
STOCK_SHA256="0e5581353f2afa0dcc514a11e64a69e3b168da04d5e85d92b8c820b69847d6fd"
cache="$HOME/Library/Caches/tower-cef"
mkdir -p "$cache"

name="$NAME+video" sum="$OWN_SHA256"
if [[ -n "${TOWER_STOCK_KERNEL:-}" || ! -f "$cache/$name.tar.xz" ]]; then
    name="$NAME" sum="$STOCK_SHA256"
    echo "用官方内核：部分视频网站放不了视频" >&2
fi
sdk="$cache/$name"
if [[ "$(cat "$sdk/.sha256" 2>/dev/null)" != "$sum" ]]; then
    archive="$sdk.tar.xz"
    if [[ ! -f "$archive" ]]; then
        curl -fL --progress-bar "https://cef-builds.spotifycdn.com/${name//+/%2B}.tar.xz" -o "$archive.part"
        mv "$archive.part" "$archive"
    fi
    [[ "$(shasum -a 256 "$archive" | cut -d' ' -f1)" == "$sum" ]] || { echo "内核校验和对不上，不用它：$archive" >&2; exit 1; }
    rm -rf "$sdk.partial" && mkdir "$sdk.partial"
    tar -xf "$archive" -C "$sdk.partial" --strip-components=1
    echo "$sum" > "$sdk.partial/.sha256"
    rm -rf "$sdk" && mv "$sdk.partial" "$sdk"
fi

# 官方胶水层，必须和内核同一版
out="$here/../packaging/bin/kernel/$name"
glue="$out/libcef_dll_wrapper/libcef_dll_wrapper.a"
if [[ ! -f "$glue" ]]; then
    cmake -S "$sdk" -B "$out" -DCMAKE_BUILD_TYPE=Release >/dev/null
    cmake --build "$out" --target libcef_dll_wrapper -j 4 >/dev/null
fi
flags=(-std=c++20 -fobjc-arc -fno-rtti -O2 -mmacosx-version-min=13.0 -I "$sdk" -framework Cocoa)
clang++ "${flags[@]}" -framework UniformTypeIdentifiers -dynamiclib -install_name @rpath/TowerChromium.dylib "$here/TowerChromium.mm" "$glue" -o "$out/TowerChromium.dylib"
clang++ "${flags[@]}" "$here/Helper.mm" "$glue" -o "$out/TowerHelper"

frameworks="$app/Contents/Frameworks"
kernel="$frameworks/Chromium Embedded Framework.framework"
rm -rf "$frameworks" && mkdir -p "$frameworks"
ditto "$sdk/Release/Chromium Embedded Framework.framework" "$kernel"
cp "$sdk/LICENSE.txt" "$app/Contents/Resources/CEF-LICENSE.txt"
cp "$sdk/CREDITS.html" "$app/Contents/Resources/Chromium-CREDITS.html"
cp "$out/TowerChromium.dylib" "$frameworks/"
# 网站登录用钥匙串里 Tower 自己的钥匙锁，内核按这个名字去取
python3 "$here/rename_keychain_item.py" "$kernel/Chromium Embedded Framework" >/dev/null

sign=(codesign --force --sign "$identity")
[[ "$identity" == - ]] || sign+=(--options runtime)
id=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$app/Contents/Info.plist")
# 子进程的名字和位置是内核定的，差一个都起不来
for role in "" GPU Renderer Plugin Alerts; do
    title="Tower Helper${role:+ ($role)}" bundle="$frameworks/Tower Helper${role:+ ($role)}.app"
    mkdir -p "$bundle/Contents/MacOS"
    cp "$out/TowerHelper" "$bundle/Contents/MacOS/$title"
    plutil -create xml1 "$bundle/Contents/Info.plist"
    for pair in "CFBundleIdentifier=$id.helper${role:+.$(tr 'A-Z' 'a-z' <<<"$role")}" "CFBundleName=$title" "CFBundleExecutable=$title" CFBundlePackageType=APPL CFBundleVersion=1 LSMinimumSystemVersion=13.0; do
        plutil -insert "${pair%%=*}" -string "${pair#*=}" "$bundle/Contents/Info.plist"
    done
    "${sign[@]}" --entitlements "$here/HelperJIT.entitlements" "$bundle"
done
# 从里往外签，不然外层的签名对不上
for file in "$kernel/Libraries/"*.dylib "$frameworks/TowerChromium.dylib" "$kernel"; do "${sign[@]}" "$file"; done
