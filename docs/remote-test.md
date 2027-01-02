# 把重测试分给 Windows

[← 回到首页](../README.md)

Windows 可为 Mac 分担重测试：bcrypt、Office 转换（soffice/x2t）、Playwright 真浏览器和长耗时回归。额度（是否接单 + CPU 上限）**只在 Windows 小窗里由用户决定**；Mac 侧只能查、只能派、只能停。

`tower_app/remote_test/mcp.py` 是 stdio FastMCP 入口，惰性导入 `mcp==1.26.0`，复用既有 SSH client，不绕过 Windows 的启用与 CPU 档位，也不暴露任意 shell。工具面固定四项：

| 工具 | 作用 | 关键行为 |
|---|---|---|
| `status()` | 读 Windows 额度与在途任务 | 离线返回 `code=offline` 与原因 |
| `test(test, sources, timeout=300)` | 先查状态，再同步配置仓库内显式源码并跑一个 pytest 目标 | 只在 `enabled=true` 且 `active=null` 时提交；返回 `passed`/`test_failed`/`disabled`/`busy`/`offline`/`failed` |
| `stop_current_task(reason="")` | 关闭接单 + 终止在途测试进程树 | 落一条动作记录，之后需用户在 Windows 重新勾选 |
| `actions(limit=10)` | 最近的停止/运行记录 | 用于核对停止与派测行为 |

`disabled`、`busy`、`offline` 一律返回原因和处置，不代开开关，也不改在 Mac 重跑重测试。MCP 仓库根固定在 `TOWER_REMOTE_TEST_REPO`，工具参数不能覆盖；其他项目应由该项目配置自己的 MCP 根。测试进程与浏览器/soffice 后代仍走 Job Object 限额与临时目录清理。

命令行等价物（Tower 仓库根目录）：

```zsh
python3 -m tower_app.remote_test remote status
python3 -m tower_app.remote_test remote run tests/test_x.py --source tower_app/x.py --source tests/test_x.py --timeout 300
python3 -m tower_app.remote_test remote stop --reason "重测结束"
python3 -m tower_app.remote_test remote actions
```

**Tower 项目级接入**（不改全局设置）：

- Codex：`.codex/config.toml` 的 `[mcp_servers.remote-test]`
- OpenCode：`opencode.json` 的 `mcp.remote-test`
- Claude Code：`.mcp.json` 的 `mcpServers.remote-test`

三处当前都把 `TOWER_REMOTE_TEST_REPO` 指向 Tower 主仓库；在其他项目启用时，需把 MCP 根配置为该项目的 checkout。MCP 只从该配置根打包源码，不会自动跟随发起任务的 worktree；未合入的分支若要远程测试，先临时把此根改为对应 worktree 并确认源码齐全，测试后恢复，临时路径不要提交，否则可能误测 main 旧代码。派测规程（何时该派、如何查状态、源码怎么列、Windows 不可用怎么办）见 `skills/remote-test/SKILL.md`——轻量测试仍在本地跑。

工具实现与 Windows 侧目录、`tool-paths.md` 约定见 `tower_app/remote_test/README.md`。新增测试：

```zsh
python3 -m unittest tests.test_remote_test_mcp tests.test_remote_test_client \
  tests.test_remote_test_policy tests.test_remote_test_runner tests.test_remote_test_winjob tests.test_remote_test_native
```

`test_remote_test_native` 在 Mac 跳过。MCP 测试只在装有 SDK 的环境跑，普通 Tower 仍只用标准库。
