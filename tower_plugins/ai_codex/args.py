"""Codex 起会话参数：派活分工的模型值带 `pool:` 前缀时走同事的 codex-pool 号池。

号池是 ~/.codex/pool.config.toml 里的 profile `pool`（密钥由 auth.command 从钥匙串现取，
本机 18090 隧道由 launchd 常驻），起法 `codex -p pool -m <型号>`；其余模型照旧 `-m <型号>`。
"""

POOL = "pool:"


def launch_args(model, effort):
    """-> codex 附加参数列表（不含 codex 本身）。"""
    model = model or ""
    parts = []
    if model.startswith(POOL):
        parts.append(("-p", "pool"))
        model = model[len(POOL):]
    parts += [("-m", model), ("-c", f'model_reasoning_effort="{effort}"' if effort else "")]
    return [x for flag, v in parts if v for x in (flag, v)]
