#!/bin/sh
# 安装看板为常驻 launchd 服务（label com.tower.ipad-mirror，KeepAlive，端口 8792）。
# 用法: sh install_mirror_launchd.sh [local|wifi|tailscale|all]
#   谁能打开看板：local 只有这台电脑；wifi 加上同一 Wi-Fi；tailscale 加上你的 Tailscale 设备；all 两样都加。
#   看板没有口令，能打开就能往终端发命令。不写参数时：在终端里会问一句；问不了就沿用上次装的，没装过就 local。
# 步骤：① CSRF 密钥 .local/ipad-mirror.key 不存在就生成（chmod 600）
#      ② 语法检查 mirror_server.py ③ 渲染 plist（render_plist.py 换 __HOME__/__REPO__）并写入 ~/Library/LaunchAgents/ ④ launchctl bootstrap
# 最后打印访问地址（不要口令，口令文件只当 CSRF 密钥）。任一步失败以非 0 退出。
set -eu

REPO=$(cd "$(dirname "$0")/../../.." && pwd)
LABEL="com.tower.ipad-mirror"
PLIST_SRC="$REPO/skills/central-hub/templates/${LABEL}.plist"
PLIST_DST="$HOME/Library/LaunchAgents/${LABEL}.plist"
KEY="$REPO/.local/ipad-mirror.key"

# 上次装的开放了哪些网卡（只认 --bind 的值；文件读不懂就停下，不覆盖）
OLD=
if [ -f "$PLIST_DST" ]; then
  OLD=$(python3 -c 'import plistlib, sys
a = plistlib.load(open(sys.argv[1], "rb"))["ProgramArguments"]
print(" ".join(v for k, v in zip(a, a[1:]) if k == "--bind" and v != "127.0.0.1"))' "$PLIST_DST") || { echo "读不懂上次装的 ${PLIST_DST}，先看看它再装" >&2; exit 1; }
fi
NET=; TS=
for b in $OLD; do if [ "$b" = tailscale ]; then TS=1; else NET=1; fi; done
LAST=local
if [ -n "$NET" ] && [ -n "$TS" ]; then LAST=all; elif [ -n "$NET" ]; then LAST=wifi; elif [ -n "$TS" ]; then LAST=tailscale; fi
# 明确选了 Wi-Fi 就现查哪块是 Wi-Fi 网卡（台式机的 en0 常是网线口），不拿上次的顶替
WIFI=$(networksetup -listallhardwareports | awk '/^Hardware Port: (Wi-Fi|AirPort)$/ {getline; print $2; exit}')
OPEN=${1:-}
if [ -z "$OPEN" ] && [ -t 0 ]; then
  echo "谁能打开看板？看板没有口令，能打开的人就能往你的终端发命令。" >&2
  echo "  1 只有这台电脑   2 加上同一 Wi-Fi 的设备   3 加上我的 Tailscale 设备   4 Wi-Fi 和 Tailscale 都要" >&2
  if [ -n "$OLD" ]; then echo "  直接回车：照上次的不变（这台电脑，加上 ${OLD}）" >&2; else echo "  直接回车：只有这台电脑" >&2; fi
  printf '选 1-4：' >&2
  read -r OPEN || OPEN=
fi
KEEP=
[ -n "$OPEN" ] || { KEEP=1; OPEN=$LAST; }
case "$OPEN" in
  1|local) OPEN=local; BINDS= ;;
  2|wifi) OPEN=wifi; BINDS="--bind $WIFI" ;;
  3|tailscale) OPEN=tailscale; BINDS="--bind tailscale" ;;
  4|all) OPEN=all; BINDS="--bind $WIFI --bind tailscale" ;;
  *) echo "看不懂「${OPEN}」，只认 local、wifi、tailscale、all" >&2; exit 2 ;;
esac
if [ -n "$KEEP" ]; then  # 没另选：上次监听哪些地址，原样留着
  BINDS=; WIFI=
  for b in $OLD; do BINDS="$BINDS --bind $b"; [ "$b" = tailscale ] || WIFI="$WIFI${WIFI:+ }$b"; done
fi
case "$OPEN" in wifi|all) [ -n "$WIFI" ] || { echo "这台电脑没找到 Wi-Fi 网卡，请改选 local 或 tailscale" >&2; exit 2; } ;; esac

if [ ! -s "$KEY" ]; then
  mkdir -p "$REPO/.local"
  (umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(18))' > "$KEY")
  echo "已生成口令文件 $KEY" >&2
fi

if ! python3 -m py_compile "$REPO/skills/central-hub/scripts/mirror_server.py"; then
  echo "mirror_server.py 语法检查未通过，中止安装" >&2
  exit 1
fi

if [ ! -f "$PLIST_SRC" ]; then
  echo "plist 模板不存在: $PLIST_SRC" >&2
  exit 1
fi
mkdir -p "$(dirname "$PLIST_DST")"
NEW="$PLIST_DST.new"; BAK="$PLIST_DST.bak"; DOMAIN="gui/$(id -u)"
python3 "$REPO/skills/central-hub/scripts/render_plist.py" "$PLIST_SRC" -o "$NEW" $BINDS

# 停服务是异步的，刚停完马上装会被拒，等一等再试
load() {
  n=0
  until launchctl bootstrap "$DOMAIN" "$PLIST_DST"; do
    n=$((n + 1)); [ "$n" -lt 10 ] || return 1
    sleep "${TOWER_INSTALL_WAIT:-1}"
  done
}
WAS=; launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1 && WAS=1
if [ -n "$WAS" ] && [ ! -f "$PLIST_DST" ]; then
  rm -f "$NEW"; echo "看板在跑，但它的配置文件不见了，换不成时没法恢复。先跑 uninstall_mirror_launchd.sh 再装" >&2; exit 1
fi
[ ! -f "$PLIST_DST" ] || cp -p "$PLIST_DST" "$BAK"
# 先换文件再停服务：文件换不动时旧服务一直在跑
if ! mv "$NEW" "$PLIST_DST"; then
  rm -f "$NEW" "$BAK"; echo "配置文件换不动，什么都没改" >&2; exit 1
fi
if [ -n "$WAS" ] && ! launchctl bootout "$DOMAIN/$LABEL"; then
  mv "$BAK" "$PLIST_DST"; echo "停不掉正在跑的看板，已恢复上次的配置" >&2; exit 1
fi
if ! load; then
  echo "新配置加载失败" >&2
  if [ -f "$BAK" ]; then
    mv "$BAK" "$PLIST_DST"
    if [ -z "$WAS" ]; then echo "已恢复上次的配置" >&2
    elif load; then echo "已恢复上次的配置和服务" >&2
    else echo "上次的配置已恢复，但看板没起来，稍后再跑一次本脚本" >&2; fi
  else
    rm -f "$PLIST_DST"
  fi
  exit 1
fi
rm -f "$BAK"

echo "已安装并加载 ${LABEL}（日志见 $REPO/.local/ipad-mirror.log）"
echo "访问地址: http://127.0.0.1:8792/（这台电脑）"
case "$OPEN" in wifi|all) echo "同一 Wi-Fi（网卡 ${WIFI}）: http://$(scutil --get LocalHostName).local:8792/" ;; esac
case "$OPEN" in tailscale|all) echo "Tailscale: http://<这台电脑的 Tailscale 名字或 IP>:8792/" ;; esac
echo "想换：再跑一次本脚本"
