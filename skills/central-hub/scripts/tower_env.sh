#!/bin/sh
# 本地配置 .local/tower.env 的 sh 读取入口（Python 侧对应 tower_app/local_config.py，规则相同）：
# 环境变量（变量存在即生效，空串 = 显式停用）> 文件 > 空。被 `.` 引入，调用方先设 TOWER_ROOT=仓库根。
# 用法: tower_cfg KEY              缺键输出空
#       tower_cfg_require KEY      缺键写 stderr 并返回 1，成功输出值
# 文件路径 TOWER_LOCAL_ENV 可覆盖；默认 <主仓库>/.local/tower.env（worktree 里截回主仓库）。

tower_env_file() {
  if [ -n "${TOWER_LOCAL_ENV:-}" ]; then printf '%s' "$TOWER_LOCAL_ENV"; return; fi
  _root=${TOWER_ROOT%%/.claude/worktrees/*}
  printf '%s' "$_root/.local/tower.env"
}

tower_cfg() {
  eval "_set=\${$1+x}"
  if [ -n "$_set" ]; then eval "printf '%s' \"\${$1}\""; return 0; fi
  _f=$(tower_env_file)
  # 文件不存在/不可读/不是 UTF-8 一律当缺失，且不往 stderr 漏报错（与 tower_app/local_config.py 一致）
  [ -f "$_f" ] && [ -r "$_f" ] || return 0
  iconv -f UTF-8 -t UTF-8 "$_f" >/dev/null 2>&1 || return 0
  sed -n "s/^[[:space:]]*\(export[[:space:]][[:space:]]*\)\{0,1\}$1[[:space:]]*=//p" "$_f" | tail -n 1 \
    | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/" 2>/dev/null
}

tower_cfg_require() {
  _v=$(tower_cfg "$1")
  if [ -z "$_v" ]; then
    echo "缺配置 $1：写进 $(tower_env_file)（格式见仓库根 tower.env.example），或设同名环境变量" >&2
    return 1
  fi
  printf '%s' "$_v"
}
