#!/bin/bash
# 重装 Tower 之后，以前存的网站账号还读得到、改得了、删得掉，不弹窗问用户；别的程序读不到。
# 做法：用正式的签名身份签两个内容不同的小程序，当作新旧两版，读写同一条测试条目；要弹窗的一律当失败。
set -euo pipefail
cd "$(dirname "$0")/.."
identity=${TOWER_CODESIGN_IDENTITY:-$(security find-identity -v -p codesigning 2>/dev/null | awk -F'"' 'NR==1{print $2}')}
[[ -n "$identity" ]] || { echo "找不到可用的 codesigning 身份；用 TOWER_CODESIGN_IDENTITY 指定。" >&2; exit 1; }
work=$(mktemp -d) service=test.tower.logins.check
clean() {
    "$work/old" delete >/dev/null 2>&1 || true
    ! security find-generic-password -s "$service" >/dev/null 2>&1 || echo "测试条目没清掉，请到「钥匙串访问」里删掉 ${service}" >&2
    rm -rf "$work"
}
trap clean EXIT
for build in old new; do
    mkdir "$work/$build.src"
    cat > "$work/$build.src/main.swift" <<SWIFT
import Foundation
import Security
_ = SecKeychainSetUserInteractionAllowed(false)
let logins = SiteLogins(vault: KeychainVault(service: "$service"))
let site = "https://check.invalid", words = CommandLine.arguments, build = "$build"
switch words[1] {
case "save": print(logins.save(.init(user: build, password: words[2]), site: site, company: "甲公司"))
case "read": print(logins.login(site, company: "甲公司")?.password ?? "读不到")
default: print(logins.save(nil, site: site, company: "甲公司"), logins.vault.names().count)
}
SWIFT
    xcrun swiftc -suppress-warnings -o "$work/$build" "$work/$build.src/main.swift" Sources/Mac/SiteLogins.swift Sources/Shared/BrowserURL.swift
done
cp "$work/new" "$work/stranger"
for build in old new; do codesign --force --sign "$identity" --options runtime --identifier test.tower.logins "$work/$build" 2>/dev/null; done
codesign --force --sign - --identifier stranger "$work/stranger" 2>/dev/null

expect() { # 应有的结果 说明 程序 参数…
    local want=$1 what=$2 got; shift 2
    got=$("$work/$1" "${@:2}")
    [[ "$got" == "$want" ]] || { echo "FAIL ${what}：应为「${want}」，实际「${got}」"; exit 1; }
    echo "PASS ${what}"
}
expect true "旧版存" old save one
expect one "新版读得到旧版存的" new read
expect true "新版改" new save two
expect two "改完是新的" new read
expect 读不到 "别的程序读不到" stranger read
expect "true 0" "新版删得掉旧版存的" new delete
echo "ALL PASS"
