#!/bin/bash
# 自己做一份能放视频的 Chromium 内核（CEF）。
#
# 官方放出来的成品不带 H.264、AAC，B 站、抖音这类网站会说「浏览器不支持播放」。
# 这里用官方源码和官方脚本，一行代码不改，只多开 proprietary_codecs、ffmpeg_branding=Chrome 两个开关，
# 做出来的目录和官方 minimal 包一样，build-chromium.sh 直接能用。
#
# 用法：Scripts/build-cef.sh sync|build|pack
#   sync   下载源码和工具，断了自动接着下；整个退出了，重跑也从断的地方接着下。
#   build  低优先级编译，有测试要跑就让路；中断后重跑会接着编。
#   pack   打成 SDK 放进 ~/Library/Caches/tower-cef/，另存一份到主仓库 .local/cef/，打印校验和。
# 要约 100GB 空间和带 Metal 工具的 Xcode 26，做完可以把 src.noindex 整个删掉。升级内核时改下面三行，再从 sync 做一遍，
# 最后把打印的名字和校验和写进 build-chromium.sh。
set -euo pipefail

CEF_BRANCH=8078
CEF_COMMIT=ee5e2fa6b9f1e76853dbb0e88f866bbbca58ee78
CEF_NAME="cef_binary_156.0.35+gee5e2fa+chromium-156.0.8078.149_macosarm64_minimal"   # 官方脚本打出来的目录名

cache="$HOME/Library/Caches/tower-cef"
work="${TOWER_CEF_WORK:-$cache/src.noindex}"   # 带 .noindex，聚焦搜索不会去扫这几十万个文件
jobs="${TOWER_CEF_JOBS:-6}"
here=$(cd "$(dirname "$0")" && pwd)
local_dir="$(dirname "$(git -C "$here" rev-parse --path-format=absolute --git-common-dir)")/.local"
log="$local_dir/cef-build.log"
src="$work/chromium/src"
whole="$work/.whole-$CEF_COMMIT"   # 源码、依赖、工具都下全了才有它
version=${CEF_NAME#*+chromium-}; version=${version%%_*}
export DEVELOPER_DIR="${TOWER_CEF_XCODE:-/Applications/Xcode-26.3.0.app}/Contents/Developer"
run_id=$(date +%m%d-%H%M%S)-$$
mkdir -p "$work" "$(dirname "$log")"

say() { echo "$(date '+%F %T') [$run_id] $*" | tee -a "$log"; }
git --version >/dev/null || { say "$DEVELOPER_DIR 用不了，连 git 都跑不起来；用 TOWER_CEF_XCODE 指定 Xcode 26"; exit 1; }   # 不先拦住，下面会当成源码不全给删掉
trap 'code=$?; [[ $code -eq 0 ]] || say "停在这一步，退出码 ${code}；源码和已编好的都还在，重跑同一条命令会接着做"' EXIT

# 工具自己的缓存、配置都放进工作目录，不动用户主目录；不往外报使用统计。
export DEPOT_TOOLS_METRICS=0 VPYTHON_VIRTUALENV_ROOT="$work/vpython" CIPD_CACHE_DIR="$work/cipd" GIT_CONFIG_GLOBAL="$work/gitconfig"
# 走代理时单条连接常常掉到每秒几十 KB：让工具各开各的连接，git 慢过头就断开重来。
export GODEBUG=http2client=0 GIT_HTTP_LOW_SPEED_LIMIT=30000 GIT_HTTP_LOW_SPEED_TIME=180 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
touch "$GIT_CONFIG_GLOBAL"

# 官方脚本原样跑，只是下载类命令断了就等一会儿再来：它自己不会重试，半截的源码目录还会被当成下完了。
automate() {
    curl -fsSL --retry 5 -o "$work/automate-git.py" "https://raw.githubusercontent.com/chromiumembedded/cef/$CEF_COMMIT/tools/automate/automate-git.py"
    LOG="$log" RUN="$run_id" python3 -c '
import os, runpy, subprocess, sys, time
real, log, run = subprocess.check_call, os.environ["LOG"], os.environ["RUN"]
def patient(command, **more):
    quick = total = 0
    while True:
        start = time.time()
        try:
            return real(command, **more)
        except subprocess.CalledProcessError as error:
            quick, total = quick + 1 if time.time() - start < 60 else 0, total + 1
            if command[0] not in ("gclient", "git", "update_depot_tools") or quick > 5 or total > 40: raise
            with open(log, "a") as file: print(time.strftime("%F %T"), f"[{run}] 第 {total} 次断了，退出码 {error.returncode}，20 秒后接着下：", *command[:3], file=file)
            time.sleep(20)
subprocess.check_call = patient
sys.argv = sys.argv[1:]
# 上次断在半路：官方脚本看见源码目录在就当下全了，先把剩下的补完。
unfinished = os.environ.get("UNFINISHED")
if unfinished:
    os.environ["PATH"] = os.path.join(os.path.dirname(os.path.dirname(unfinished)), "depot_tools") + os.pathsep + os.environ["PATH"]
    pinned = dict(os.environ, DEPOT_TOOLS_UPDATE="0")   # 用官方钉住的那版工具，别让它自己先升级
    for step in (["gclient", "sync", "--nohooks", "--no-history"], ["gclient", "runhooks"]): patient(step, cwd=os.path.dirname(unfinished), env=pinned)
runpy.run_path(sys.argv[0], run_name="__main__")
' "$work/automate-git.py" --download-dir="$work" --branch=$CEF_BRANCH --checkout=$CEF_COMMIT \
        --no-chromium-history --with-pgo-profiles --no-debug-build --arm64-build "$@"
}

# 这一版内核官方用 macOS 26 的 SDK 编，别拿更新的 Xcode 顶替；Metal 工具要另外下，缺了编到一半才报错，先查。
need_xcode() {
    local sdk; sdk=$(xcrun --sdk macosx --show-sdk-version 2>/dev/null || true)
    [[ $sdk == 26.* ]] || { say "要用 Xcode 26，$DEVELOPER_DIR 带的是「${sdk:-没找到}」；用 TOWER_CEF_XCODE 指定"; exit 1; }
    xcrun metal --version >/dev/null 2>&1 || { say "缺 Metal 工具，先跑：DEVELOPER_DIR=$DEVELOPER_DIR xcodebuild -downloadComponent MetalToolchain"; exit 1; }
}

case "${1:-}" in
sync)
    say "sync 开始 ${CEF_NAME}，剩余空间 $(df -g "$work" | awk 'NR==2 {print $4}')GB"
    [[ -f $whole ]] || rm -f "$work"/.whole-*   # 要动源码了，别的版本的完成标记不能留
    if [[ -d $src && ! -f $whole ]]; then
        # 只补依赖要两样都对：主仓库取全了（文件写完才有 HEAD），而且就是这一版。否则接不上，连里面写死的旧版本号一起删掉重来。
        if git --git-dir="$src/.git" rev-parse -q --verify HEAD >/dev/null && [[ "$(cut -d= -f2 "$src/chrome/VERSION" | paste -sd. -)" == "$version" ]]; then
            export UNFINISHED="$src"; say "上次没下完，接着下"
        else say "源码不全或不是 ${version}，删掉重下"; rm -rf "$work/chromium"; fi
    fi
    automate --no-build --no-distrib >>"$work/sync.log" 2>&1
    touch "$whole"
    say "sync 完成，源码 $(du -sg "$work" | cut -f1)GB"
    ;;
build)
    need_xcode
    [[ -f $whole ]] || { say "源码没下全，先跑 $0 sync"; exit 1; }
    renice -n 15 -p $$ >/dev/null   # 编译跟着降优先级，别的活先跑
    caffeinate -i -w $$ &           # 编完之前不让电脑自己睡着
    say "build 开始，同时编 ${jobs} 份，$(xcodebuild -version | tr '\n' ' ')"
    # 和官方成品一样是正式版优化、带性能档案，只多视频两个开关；不要调试符号，省几十 GB 和不少内存。
    export GN_DEFINES="is_official_build=true proprietary_codecs=true ffmpeg_branding=Chrome symbol_level=0 blink_symbol_level=0 v8_symbol_level=0 enable_dsyms=false"
    export GN_OUT_CONFIGS=Release_GN_arm64 SISO_LIMITS="local=$jobs" NINJA_CORE_LIMIT="$jobs"
    set -m   # 编译自成一组进程，好整组停下、接着跑
    automate --no-update --force-build --no-distrib --build-target=cefclient >>"$work/build.log" 2>&1 &
    group=$!
    set +m
    # 列出编译的所有进程，前面标上它属于第几份活：总调度是 0，其余按先后 1、2、3…。编译器各自成组，按组停不住，得顺着父子关系找。
    family() {
        ps -Ao pid=,ppid=,args= | awk -v top=$group '{up[$1]=$2; if (/siso spawn-helper/) hub[$1]=1}
            END {for (p in up) {job=0; for (q=p; q!=top && q>1 && (q in up); q=up[q]) if (up[q] in hub) job=q; if (q==top) print job, p}}' |
            sort -n | awk 'BEGIN {last=-1} $1!=last {last=$1; n++} {print n-1, $2}'
    }
    # 只让前几份接着跑，其余的停在原地；-1 是连总调度全停。
    keep() {
        family | awk -v keep=$1 '$1>keep {print $2}' | xargs kill -STOP 2>/dev/null || true
        family | awk -v keep=$1 '$1<=keep {print $2}' | xargs kill -CONT 2>/dev/null || true
    }
    trap 'keep 99; kill -- -$group 2>/dev/null; exit 143' INT TERM HUP
    # 测试都压在慢核上跑，有测试时只留 4 份占快核，两边都能走；有测试在排队而负载又过了 20（排队器不放行），才全停到它进去。
    # 不能见负载高就停：编译自己就能把它顶上去，会变成跑十几秒、停一分钟；也不能见测试就全停，一晚上测试不断就编不完。
    tests='^[^ ]*[Pp]ython[0-9.]*( -[^m ][^ ]*( [^- ][^ ]*)?)* ([^ ]*/bin/tower-test|-m (pytest|unittest))( |$)'
    now=99
    while kill -0 $group 2>/dev/null; do
        if ! pgrep -qf "$tests"; then want=99
        elif [[ $(sysctl -n vm.loadavg | awk '{print int($2)}') -ge 20 && -n $(find "$HOME/Library/Caches/tower-test/queue" -name '*.json' -mtime -30s 2>/dev/null) ]]; then want=-1
        else want=4; fi
        if [[ $want != "$now" ]]; then
            case $want in 99) say "没有测试了，放开编" ;; 4) say "有测试在跑，只留 4 份" ;; *) say "有测试在等负载降下来，先全停" ;; esac
        fi
        [[ $want == 99 && $now == 99 ]] || keep $want   # 有新起的，所以让路时每轮都理一遍
        now=$want
        sleep 5
    done
    wait $group
    trap - INT TERM HUP
    say "build 完成，源码和产物共 $(du -sg "$work" | cut -f1)GB"
    ;;
pack)
    say "pack 开始"
    made="$src/cef/binary_distrib/$CEF_NAME"
    rm -rf "$made"
    # 不经官方总脚本：它打 minimal 包时不肯跳过调试符号，会去拷我们没生成的那份，几小时白编。
    (cd "$src/cef/tools" && DEPOT_TOOLS_UPDATE=0 PATH="$work/depot_tools:$PATH" python3 make_distrib.py --output-dir="$src/cef/binary_distrib" \
        --allow-partial --ninja-build --arm64-build --minimal --no-symbols --no-docs --no-archive) >>"$work/build.log" 2>&1
    [[ -f "$made/include/cef_app.h" && -d "$made/Release/Chromium Embedded Framework.framework" ]] || { say "打出来的目录不完整：$made"; exit 1; }
    archive="$cache/$CEF_NAME+video.tar.xz"
    tar --options xz:threads=4 -cJf "$archive.part" -C "$(dirname "$made")" "$CEF_NAME"
    mv "$archive.part" "$archive"
    mkdir -p "$local_dir/cef"
    cp "$archive" "$local_dir/cef/"
    say "pack 完成：$(basename "$archive") $(shasum -a 256 "$archive" | cut -d' ' -f1)"
    ;;
*) echo "用法：$0 sync|build|pack" >&2; exit 2 ;;
esac
