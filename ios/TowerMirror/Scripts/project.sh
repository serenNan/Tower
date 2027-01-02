#!/bin/sh
# 生成 Xcode 工程，最后一行打印该用哪个。有附加源码目录就生成带上它的 TowerOwn.xcodeproj（不进仓库），没有就用仓库里的。
# 附加目录默认是主仓库的 .local/private/ios，用 TOWER_PRIVATE_DIR 指别处；改了公开部分要更新仓库里那份：project.sh --public
# 指定了 TOWER_PRIVATE_DIR，或 TOWER_IOS_EXTRAS 非空（这台机器必须带附加功能）时，找不到附加源码就报错
set -e
cd "$(dirname "$0")/.."
here=$(pwd -P)
if [ "$1" = --public ]; then
  xcodegen generate -q
  echo TowerMirror.xcodeproj
  exit 0
fi
if [ -n "$TOWER_PRIVATE_DIR" ]; then
  extra=$TOWER_PRIVATE_DIR/ios
  need=1
else
  common=$(git rev-parse --path-format=absolute --git-common-dir)
  extra=$(dirname "$common")/.local/private/ios
  need=$TOWER_IOS_EXTRAS
fi
if [ ! -f "$extra/project.yml" ]; then
  if [ -n "$need" ]; then
    echo "$extra 里找不到附加源码" >&2
    exit 1
  fi
  echo TowerMirror.xcodeproj
  exit 0
fi
extra=$(cd "$extra" && pwd -P)
cat > Own.yml <<YML
name: TowerOwn
include: [project.yml, $extra/project.yml]
targets:
  TowerMirror:
    entitlements: {path: Own.entitlements}
    info: {path: Own-Info.plist}
    settings: {base: {INFOPLIST_FILE: Own-Info.plist}}
  TowerWidget:
    info: {path: Own-Widget-Info.plist}
    settings: {base: {INFOPLIST_FILE: Own-Widget-Info.plist}}
YML
TOWER_PUBLIC=$here TOWER_EXTRA=$extra xcodegen generate -q --spec Own.yml
echo TowerOwn.xcodeproj
