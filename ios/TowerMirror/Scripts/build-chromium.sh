#!/bin/bash
# 构建带内嵌 Chromium 的 Mac 版 Tower（Release）。
#
# 这是 Mac 正式版唯一的构建方式：右侧浏览器内核是 Chromium，
# 直接 xcodebuild 只会得到 WebKit 调试壳，功能与正式包不一致。
#
# 用法：Scripts/build-chromium.sh [--sdk <CEF SDK 目录> | --stock] [--out <输出目录>] [--verify] [--install]
#   默认用 build-cef.sh 自己编的内核（能放视频），从 ~/Library/Caches/tower-cef/ 或主仓库 .local/cef/ 取。
#   --stock   改用官方成品（自动下载，约 100MB）：别的都一样，只是 B 站、抖音这类视频放不了。
#   默认产物：ios/TowerMirror/build/chromium/Tower.app
#   --verify  构建后跑运行时自检（默认开；--no-verify 跳过，写在 --install 前后都算数）。
#             像素自检要有已登录的图形会话：它抓自己窗口的截图，锁屏或纯 SSH 会话里拿不到像素，
#             这一项会打印原因并跳过，不挡安装；只有抓到像素却不是目标色才判黑屏失败。
#   --install 装到 ~/Applications/Tower.app（会先退出旧版）。没显式写 --verify / --no-verify 时自动开自检。
set -euo pipefail

# 内核版本与校验和：升级时先用 build-cef.sh 编一份，再改这三行。
CEF_NAME="cef_binary_156.0.35+gee5e2fa+chromium-156.0.8078.149_macosarm64_minimal"
CEF_SHA256="594f6e746b2f64d52bea09a9161738067cb1200956395697669a62d9192e2179"
STOCK_SHA256="0e5581353f2afa0dcc514a11e64a69e3b168da04d5e85d92b8c820b69847d6fd"
CEF_CACHE="$HOME/Library/Caches/tower-cef"

root=$(cd "$(dirname "$0")/.." && pwd)
sdk=
stock=0
out="$root/build/chromium"
verify=1
install=0
# 用户显式说过 --no-verify / --verify 就以他为准：--install 只在没表态时默认打开自检。
verifyChoice=none

while [[ $# -gt 0 ]]; do
    case "$1" in
        --sdk) sdk="$2"; shift 2 ;;
        --stock) stock=1; shift ;;
        --out) out="$2"; shift 2 ;;
        --verify) verify=1; verifyChoice=on; shift ;;
        --no-verify) verify=0; verifyChoice=off; shift ;;
        --install) install=1; shift ;;
        *) echo "未知参数：$1" >&2; exit 2 ;;
    esac
done

# 装了包却不验，等于把「黑屏也照装」当默认；没显式表态时 --install 自动补上自检。
if [[ $install -eq 1 && $verifyChoice == none ]]; then verify=1; fi

fetch_sdk() {
    local name="$CEF_NAME+video" sum="$CEF_SHA256" archive kept
    [[ $stock -eq 0 ]] || { name="$CEF_NAME"; sum="$STOCK_SHA256"; }
    local dir="$CEF_CACHE/$name"
    # 解好的目录记着自己的校验和：同一版本重编过，旧的那份不能接着用。
    if [[ "$(cat "$dir/.sha256" 2>/dev/null)" == "$sum" ]]; then echo "$dir"; return; fi
    archive="$dir.tar.xz"
    mkdir -p "$CEF_CACHE"
    if [[ ! -f "$archive" && $stock -eq 1 ]]; then
        echo "下载官方内核：$name" >&2
        # 这个函数在 $( ) 里跑，set -e 管不到：断了要自己停，不然半截的会被当成下好的。
        curl -fL --progress-bar "https://cef-builds.spotifycdn.com/$name.tar.xz" -o "$archive.part" || { echo "官方内核没下完，重跑一次" >&2; exit 1; }
        mv "$archive.part" "$archive"
    elif [[ ! -f "$archive" ]]; then
        kept="$(dirname "$(git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)")/.local/cef/$name.tar.xz"
        [[ -f "$kept" ]] || { echo "找不到自己编的内核：依次跑 Scripts/build-cef.sh 的 sync、build、pack，或加 --stock 先用官方成品（放不了视频）" >&2; exit 1; }
        archive="$kept"
    fi
    [[ "$(shasum -a 256 "$archive" | cut -d' ' -f1)" == "$sum" ]] || { echo "内核校验和对不上，不用它：$archive" >&2; exit 1; }
    # 解到临时目录再改名，避免半截目录被当成可用缓存。
    rm -rf "$dir.partial"
    mkdir -p "$dir.partial"
    tar -xf "$archive" -C "$dir.partial" --strip-components=1 && [[ -f "$dir.partial/include/cef_app.h" ]] || { echo "内核解包不完整" >&2; exit 1; }
    echo "$sum" > "$dir.partial/.sha256"
    rm -rf "$dir"
    mv "$dir.partial" "$dir"
    echo "$dir"
}

[[ -n "$sdk" ]] || sdk=$(fetch_sdk)

# 1) libcef_dll_wrapper：CEF 官方胶水层，必须与 SDK 同版本编译。
# 目录名带上 SDK：换了内核接着用旧胶水层，能链上，一启动就退。cmake 把产物放在 <build>/libcef_dll_wrapper/ 下。
wrapper="$out/wrapper/$(basename "$sdk")/libcef_dll_wrapper/libcef_dll_wrapper.a"
if [[ ! -f "$wrapper" ]]; then
    cmake -S "$sdk" -B "$out/wrapper/$(basename "$sdk")" -DCMAKE_BUILD_TYPE=Release >/dev/null
    cmake --build "$out/wrapper/$(basename "$sdk")" --target libcef_dll_wrapper -j 4 >/dev/null
fi

# 2) 编译 Chromium 桥：只在 TOWER_CHROMIUM 构建里链接。
clang++ -std=c++20 -fobjc-arc -fno-rtti -I "$sdk" -c "$root/ChromiumPilot/TowerChromium.mm" -o "$out/TowerChromium.o"

# 3) 主程序：Release + hardened runtime，链接 CEF 胶水层。
# CEF SDK 只有 arm64 切片，Release 默认打通用二进制会链接失败，这里显式收窄。
cd "$root"
xcodegen generate >/dev/null
xcodebuild -quiet -project TowerMirror.xcodeproj -scheme TowerMac -configuration Release \
    -derivedDataPath "$out/TowerBuild" CODE_SIGNING_ALLOWED=NO ARCHS=arm64 ONLY_ACTIVE_ARCH=NO \
    'SWIFT_ACTIVE_COMPILATION_CONDITIONS=$(inherited) TOWER_CHROMIUM' \
    "SWIFT_OBJC_BRIDGING_HEADER=$root/ChromiumPilot/TowerChromium.h" \
    "OTHER_LDFLAGS=\$(inherited) \"$out/TowerChromium.o\" \"$wrapper\" -lc++" \
    build

# 4) helper 用 SDK 的 Info.plist，但可执行文件换成自己编译的 Helper.mm。
# CEF 的沙盒初始化要走 CefScopedSandboxContext，只有按这种方式编出来的 helper 才能起子进程。
clang++ -std=c++20 -fobjc-arc -fno-rtti -I "$sdk" "$root/ChromiumPilot/Helper.mm" \
    "$wrapper" -framework Cocoa -o "$out/TowerHelper"

# 5) 装框架与 helper，改 info，逐层签名。
# 固定身份：临时 adhoc 每次 cdhash 都变，钥匙串 ACL 认不出会每次弹授权；
# 硬化运行时 + library validation 下，不同身份的框架会被主程序拒载。
identity=${TOWER_CODESIGN_IDENTITY:-$(security find-identity -v -p codesigning 2>/dev/null | awk -F'"' 'NR==1{print $2}')}
if [[ -z "$identity" ]]; then
    echo "找不到可用的 codesigning 身份；用 TOWER_CODESIGN_IDENTITY 指定，或先登录开发者账号。" >&2
    exit 1
fi
app="$out/Tower.app"
rm -rf "$app"
ditto "$out/TowerBuild/Build/Products/Release/Tower.app" "$app"
plist="$app/Contents/Info.plist"
if ! purpose=$(plutil -extract NSBluetoothAlwaysUsageDescription raw -expect string "$plist") || [[ ! "$purpose" =~ [^[:space:]] ]]; then
    echo "构建失败：Mac 主包缺少蓝牙用途说明，系统可能强制终止应用" >&2
    exit 1
fi
# CEF 要求 NSApplication 实现 CefAppProtocol 才能正确派发事件；只在 Chromium 构建里换主类。
/usr/libexec/PlistBuddy -c 'Delete :NSPrincipalClass' "$plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c 'Add :NSPrincipalClass string TowerCEFApplication' "$plist"
mkdir -p "$app/Contents/Frameworks"
rm -rf "$app/Contents/Frameworks/Chromium Embedded Framework.framework"
ditto "$sdk/Release/Chromium Embedded Framework.framework" "$app/Contents/Frameworks/Chromium Embedded Framework.framework"
# 网站登录用系统钥匙串里 Tower 自己的钥匙锁：内核按这个名字去取，主程序照着 Info.plist 里记的名字先备好。
lock=$(python3 "$root/Scripts/rename_keychain_item.py" "$app/Contents/Frameworks/Chromium Embedded Framework.framework/Chromium Embedded Framework")
/usr/libexec/PlistBuddy -c "Add :TowerBrowserLock string $lock" "$plist"

# helper 必须按 CEF 的命名规则落在框架同级，否则子进程起不来。
# 四种角色共用一个可执行文件，靠 argv 里的 --type 分流；Info.plist 按 CEF 期望的最小集自建，
# 直接复用 SDK 自带的 Chrome 风格 helper 会因为配置不匹配导致 sandbox 初始化失败。
for name in "" "(GPU)" "(Renderer)" "(Plugin)" "(Alerts)"; do
    role=${name//[()]/}
    target="Tower Helper${name:+ $name}"
    bundle="$app/Contents/Frameworks/$target.app"
    rm -rf "$bundle"
    mkdir -p "$bundle/Contents/MacOS"
    cp "$out/TowerHelper" "$bundle/Contents/MacOS/$target"
    # 变量名不能复用上面的 $plist，否则主程序 Info.plist 会被 helper 的覆盖。
    helperPlist="$bundle/Contents/Info.plist"
    plutil -create xml1 "$helperPlist"
    plutil -insert CFBundleIdentifier -string "com.serennan.towermirror.helper${role:+.$role:l}" "$helperPlist"
    plutil -insert CFBundleName -string "$target" "$helperPlist"
    plutil -insert CFBundleExecutable -string "$target" "$helperPlist"
    plutil -insert CFBundlePackageType -string APPL "$helperPlist"
    plutil -insert CFBundleVersion -string "1" "$helperPlist"
    plutil -insert LSMinimumSystemVersion -string "14.0" "$helperPlist"
    plutil -insert NSHighResolutionCapable -bool true "$helperPlist"
    codesign --force --sign "$identity" --options runtime \
        --entitlements "$root/ChromiumPilot/HelperJIT.entitlements" "$bundle"
done

# 框架内 Libraries/*.dylib 会被 helper dlopen，必须同 Team；先签内层再签整个 bundle。
for dylib in "$app/Contents/Frameworks/Chromium Embedded Framework.framework/Libraries/"*.dylib; do
    [[ -e "$dylib" ]] && codesign --force --sign "$identity" --options runtime "$dylib"
done
codesign --force --sign "$identity" --options runtime \
    "$app/Contents/Frameworks/Chromium Embedded Framework.framework"
# 主程序最后签，entitlements 只落在主 app。
codesign --force --sign "$identity" --options runtime --entitlements "$root/TowerMac.entitlements" "$app"
codesign --verify --deep --strict "$app"

# 结构自检：内核必须真在包里，别出现「脚本跑通、包还是 WebKit」的静默降级。
[[ -f "$app/Contents/Frameworks/Chromium Embedded Framework.framework/Chromium Embedded Framework" ]] \
    || { echo "构建产物缺 Chromium Framework" >&2; exit 1; }
[[ -f "$app/Contents/Frameworks/Tower Helper (Renderer).app/Contents/MacOS/Tower Helper (Renderer)" ]] \
    || { echo "构建产物缺渲染进程 helper" >&2; exit 1; }
# CEF 由 CefScopedLibraryLoader 在运行时 dlopen，不体现为 otool 依赖，改查符号与框架名。
# 注意用 grep -c 而不是 grep -q：后者提前退出会让上游 strings 收 SIGPIPE，
# 在 pipefail 下被当成失败。
symbols=$(strings "$app/Contents/MacOS/Tower")
[[ $(grep -c "tower-browser-kernel:chromium" <<<"$symbols" || true) -gt 0 ]] \
    || { echo "主程序不是 Chromium 内核（检查 TOWER_CHROMIUM 编译条件）" >&2; exit 1; }
[[ $(grep -c "tower-browser-kernel:webkit" <<<"$symbols" || true) -eq 0 ]] \
    || { echo "主程序同时带 WebKit 内核标识，构建条件混乱" >&2; exit 1; }
[[ $(grep -c "Chromium Embedded Framework" <<<"$symbols" || true) -gt 0 ]] \
    || { echo "主程序找不到 Chromium Framework 加载路径" >&2; exit 1; }
plutil -extract NSPrincipalClass raw "$plist" | grep -qx TowerCEFApplication \
    || { echo "主程序未切换到 CEF 事件主类" >&2; exit 1; }
# 符号可能来自无条件链接的桥接层，再让程序自己报一次实际内核（未编译进 Chromium 时会退 1）。
kernel=$("$app/Contents/MacOS/Tower" --print-browser-kernel 2>/dev/null || true)
[[ "$kernel" == "tower-browser-kernel:chromium" ]] \
    || { echo "自检失败：实际内核是 ${kernel:-未知}，不是 Chromium" >&2; exit 1; }

echo "已生成：$app"

if [[ $verify -eq 1 ]]; then
    if ! "$app/Contents/MacOS/Tower" --verify-chromium-panel; then
        echo "自检失败：内嵌浏览器没加载出页面" >&2
        exit 1
    fi
    if ! "$app/Contents/MacOS/Tower" --verify-chromium-bridge; then
        echo "自检失败：脚本求值或加载态回调不可用" >&2
        exit 1
    fi
    # 前两项只看标题/求值：网页加载成功但内容区整片黑时它们照样是绿的，所以必须验像素。
    # 退 2 = 自己拿不到窗口像素（锁屏、无图形会话、截图被拒），这类环境限制不该冒充黑屏，
    # 也不该挡住安装；只有「真抓到像素但不是目标色」才判失败。
    pixels=0
    "$app/Contents/MacOS/Tower" --verify-chromium-pixels || pixels=$?
    if [[ $pixels -eq 2 ]]; then
        echo "像素自检跳过：当前会话拿不到窗口截图（锁屏 / 无图形会话 / 截图被拒），黑屏回归未验证" >&2
    elif [[ $pixels -ne 0 ]]; then
        echo "自检失败：内嵌浏览器内容区没有画出网页（黑屏）" >&2
        exit 1
    fi
    if [[ $pixels -eq 0 ]]; then
        echo "自检通过：内嵌 Chromium 加载页面、执行脚本、上报加载态、内容区真实出像素均正常"
    else
        echo "自检通过（未含像素）：内嵌 Chromium 加载页面、执行脚本、上报加载态均正常"
    fi
fi

if [[ $install -eq 1 ]]; then
    osascript -e 'tell application "Tower" to quit' 2>/dev/null || true
    sleep 1
    rm -rf "$HOME/Applications/Tower.app"
    ditto "$app" "$HOME/Applications/Tower.app"
    echo "已安装：$HOME/Applications/Tower.app"
fi
