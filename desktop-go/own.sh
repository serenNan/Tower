#!/bin/sh
# 把附加功能的源码接进来（一个个链接，不进仓库），打印编译要带的标记；没有附加功能就什么都不打印。
# 附加目录默认是主仓库的 .local/private/desktop-go，用 TOWER_PRIVATE_DIR 指别处。
# 指定了 TOWER_PRIVATE_DIR，或本机配置写了 TOWER_DESKTOP_EXTRAS=1（这台电脑必须带附加功能）时，找不到就报错。own.sh --off 只拆掉链接。
set -eu
cd "$(dirname "$0")"
here=$(pwd -P)
find . -name 'own_*' -type l -exec rm {} +
if [ -d internal/own ]; then find internal/own -type l -exec rm {} + ; find internal/own -depth -type d -empty -exec rmdir {} \; ; fi
[ "${1:-}" != --off ] || exit 0
TOWER_ROOT=$(dirname "$here")
. ../skills/central-hub/scripts/tower_env.sh
if [ -n "${TOWER_PRIVATE_DIR:-}" ]; then
  from=$TOWER_PRIVATE_DIR/desktop-go
  need=1
else
  need=$(tower_cfg TOWER_DESKTOP_EXTRAS)
  common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true) # 下载的压缩包没有 git
  from=$(dirname "${common:-/没有}")/.local/private/desktop-go
fi
if [ -z "$(find "$from" -name 'own_*' -type f 2>/dev/null | head -1)" ]; then
  [ -z "$need" ] || { echo "$from 里找不到附加功能" >&2; exit 1; }
  exit 0
fi
from=$(cd "$from" && pwd -P)
(cd "$from" && find . -type f \( -name 'own_*' -o -path './internal/own/*' \) ! -name '.*') | while IFS= read -r file; do
  mkdir -p "$(dirname "$file")"
  ln -s "$from/${file#./}" "$file"
done
echo own
