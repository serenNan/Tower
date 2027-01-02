#!/bin/sh
# 给 Windows 那边的测试备一个无头浏览器，版本和这台 Mac 测试用的一样。装一次就行；换了版本再跑一遍。
# 只放进那边的 /var/tmp/tower-browser（归 root），不动系统；不要了就删掉整个目录，测试会照旧跳过、回本机。
# 用法：browser.sh <chrome-headless-shell-linux64.zip>
#   zip 从 https://cdn.playwright.dev/builds/cft/<版本>/linux64/chrome-headless-shell-linux64.zip 下，版本看本机浏览器的 --version
# 缺的系统库和中文字体（libnss3 libnspr4 libasound2t64 fonts-wqy-microhei 的 .deb）要先放在那边的 /var/tmp/tower-browser/debs。
# 先装到旁边，版本核对通过才换上；核对不过不影响正在用的。
set -eu
zip=$1
shell=$(node "$(dirname "$0")/../../../../tests/tools/playwright_shell.mjs")
value() { printf '%s' "$shell" | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
revision=$(value revision) modules=$(dirname "$(value playwright)")
want=$("$(value shell)" --version | tr -dc '0-9. ' | tr -d ' ')
[ -n "$want" ] || { echo '读不到本机浏览器的版本' >&2; exit 1; }
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
cache="$stage/home/Library/Caches/ms-playwright/chromium_headless_shell-$revision/chrome-headless-shell-mac-x64"
mkdir -p "$cache" "$stage/home/.npm/_npx/tower/node_modules" "$stage/home/.fonts"
cp -R "$modules/playwright" "$modules/playwright-core" "$stage/home/.npm/_npx/tower/node_modules/"
unzip -q "$zip" -d "$stage"
# 测试按 Mac 的摆法找浏览器，所以在那个位置放一个转手的小脚本
cat > "$cache/chrome-headless-shell" <<'RUN'
#!/bin/sh
here=$(dirname "$(readlink -f "$0")")/../../../../../..
export LD_LIBRARY_PATH="$here/root/usr/lib/x86_64-linux-gnu"
exec "$here/chrome-headless-shell-linux64/chrome-headless-shell" "$@"
RUN
chmod +x "$cache/chrome-headless-shell"
# 命令要穿过 Windows 的命令行，带引号会被拆坏：脚本和文件都走标准输入
there() { ssh -T mywin "wsl.exe -d Ubuntu --exec $*"; }
echo 'cd /var/tmp/tower-browser && rm -rf new && mkdir new' | there /bin/sh -s
COPYFILE_DISABLE=1 tar --no-xattrs -C "$stage" -czf - home chrome-headless-shell-linux64 | there /bin/tar --no-same-owner -xzf - -C /var/tmp/tower-browser/new
{ echo "want='$want'"; cat <<'RUN'; } | there /bin/sh -s | tr -d '\000' | tee "$stage/said"
set -e
cd /var/tmp/tower-browser
mkdir new/root
for one in debs/*.deb; do dpkg -x "$one" new/root; done
cp new/root/usr/share/fonts/truetype/wqy/*.ttc new/home/.fonts/
chown -R root:root new && chmod -R a+rX,go-w new
new/home/Library/Caches/ms-playwright/*/*/chrome-headless-shell --version | tee new/version
grep -qF "$want" new/version
for one in home chrome-headless-shell-linux64 root version; do rm -rf "./$one"; mv "new/$one" "$one"; done
rmdir new
echo installed
RUN
grep -qx installed "$stage/said" || { echo "没装成（本机是 $want），看上面的原因，好了再跑一遍" >&2; exit 1; }
