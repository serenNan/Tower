#!/bin/bash
# 会话睡着时守在它的终端里：打进来的字不当命令跑，先叫醒会话再送进去。
# 用法：asleep.sh <窗格> <python> <仓库根>。一直守到收到 Ctrl+C：要起助手时由 session_gate 发，用户想用命令行时自己按。
export LC_ALL=en_US.UTF-8  # 一次读一个字，不拆开汉字
screen=$(tty) saved=$(stty -g)
python=$2 root=$3 pane=$1 text='' ended=''
send() {  # 后台叫醒并送进去
  (cd "$root" && printf '%s' "$text" | "$python" -m tower_app.features.sessions.session_gate "$pane" "$screen" >/dev/null 2>&1) &
}
leave() {  # 已经按过回车的那句照样送；只打了一半的算不要了
  trap '' HUP  # 自己一退出，系统可能通知同组的都收摊，别把刚送出去的那句带走
  [ -n "$ended" ] && send
  exit 0
}
trap 'stty "$saved"' EXIT
stty -icanon -echo min 1 time 0  # 系统的整行输入最多一千来字节，再长就卡住，所以自己逐字收
# 自带的 bash 在等按键时收到信号，有时不处理也不醒：让 Ctrl+C 这些都只当普通按键送进来
stty intr undef quit undef susp undef dsusp undef lnext undef discard undef
printf '\n[Tower] 会话已休眠，发消息或点唤醒即可原样恢复\n在这里打字回车也行；想用命令行先按 Ctrl+C\n'
while IFS= read -r -d '' -n 1 c; do
  while :; do
    case $c in
      $'\003') leave ;;
      $'\177' | $'\b') [ -n "$text" ] && text=${text%?} && printf '\b \b' ;;
      $'\n') text="$text$c" ended=1; printf '\n' ;;
      *) text="$text$c"; [[ $c < ' ' ]] || printf '%s' "$c" ;;
    esac
    # 回车以后静一秒才算说完：一次粘贴的多行整段接住，最后一行没带换行也在内
    if [ -n "$ended" ]; then IFS= read -r -d '' -n 1 -t 1 c || break; else IFS= read -r -d '' -n 1 c || exit 0; fi
  done
  printf '[Tower] 正在叫醒…\n'
  send
  text='' ended=''
done
