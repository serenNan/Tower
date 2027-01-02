#!/bin/sh
# 把 Telegram 语音消息（ogg/opus，也兼容 m4a/mp3/wav）转成中文文字，只把文字打到 stdout。
# 用法: tg_transcribe.sh <音频文件>
# 用 skills venv 的 mlx_whisper（解码走 ffmpeg，ogg 直接喂），模型 mlx-community/whisper-large-v3-turbo，语言固定 zh。
set -eu
f=$1
[ -f "$f" ] || { echo "no such file: $f" >&2; exit 1; }
exec "$HOME/.claude/skills/.venv/bin/python" - "$f" <<'PY'
import sys, mlx_whisper
r = mlx_whisper.transcribe(
    sys.argv[1],
    path_or_hf_repo="mlx-community/whisper-large-v3-turbo",
    language="zh",
    initial_prompt="以下是普通话的句子。",  # 引导输出简体
    verbose=False,
)
print(r["text"].strip())
PY
