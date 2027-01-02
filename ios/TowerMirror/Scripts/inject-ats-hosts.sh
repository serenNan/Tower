#!/bin/sh
# 构建后把 TOWER_ATS_HOSTS（Local.xcconfig 注入，空格或逗号分隔的具体主机名/IP）写成 ATS 例外：
#   NSAppTransportSecurity > NSExceptionDomains > <host> > NSExceptionAllowsInsecureHTTPLoads = true
# 写进已处理的产物 Info.plist（签名在所有构建阶段之后，所以不会破坏签名）。未配置则什么都不做。
# 仓库里的 Info.plist 不含任何具体主机；NSAllowsLocalNetworking 不覆盖 100.64/10（Tailscale），所以需要这一步。
set -eu
set -f  # 关通配：主机值为裸 * 等时，for 循环不得按当前目录文件名展开
PLIST="${TARGET_BUILD_DIR}/${INFOPLIST_PATH}"
PB=/usr/libexec/PlistBuddy
HOSTS=$(printf '%s' "${TOWER_ATS_HOSTS:-}" | tr ',' ' ')
[ -n "$(printf '%s' "$HOSTS" | tr -d ' ')" ] || exit 0
[ -f "$PLIST" ] || { echo "error: 找不到产物 Info.plist: $PLIST" >&2; exit 1; }
"$PB" -c "Add :NSAppTransportSecurity dict" "$PLIST" 2>/dev/null || true
"$PB" -c "Add :NSAppTransportSecurity:NSExceptionDomains dict" "$PLIST" 2>/dev/null || true
for h in $HOSTS; do
  case "$h" in
    *[!A-Za-z0-9._-]*) echo "warning: TOWER_ATS_HOSTS 里的 '$h' 含非法字符，已跳过（只写主机名或 IP，不带 http:// 和端口）" >&2; continue ;;
  esac
  "$PB" -c "Add :NSAppTransportSecurity:NSExceptionDomains:$h dict" "$PLIST" 2>/dev/null || true
  "$PB" -c "Add :NSAppTransportSecurity:NSExceptionDomains:$h:NSExceptionAllowsInsecureHTTPLoads bool true" "$PLIST" 2>/dev/null \
    || "$PB" -c "Set :NSAppTransportSecurity:NSExceptionDomains:$h:NSExceptionAllowsInsecureHTTPLoads true" "$PLIST"
done
