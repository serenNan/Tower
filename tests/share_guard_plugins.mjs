// 沙箱守卫插件冒烟：模拟 Pi / OpenCode 的事件，走真 hook.py。用法：node tests/share_guard_plugins.mjs <仓库根>
// 需要环境变量 TOWER_SHARE_GUARD_DIR、TOWER_SHARE_WORK（测试临时目录）。输出 JSON 结果供 Python 测试断言。
import path from "node:path"
const root = process.argv[2]
const g = path.join(root, "tower_plugins/share/guard/agents")
const pi = (await import(path.join(g, "pi-share-guard.ts"))).default
const { TowerShareGuard } = await import(path.join(g, "opencode-share-guard.js"))
const out = {}
const PRE = "[外部访客·沙箱 0a1b2c3d4e5f] "
const proj = process.env.PROJ

// Pi
const h = {}
pi({ on: (ev, fn) => { h[ev] = fn } })
const ctx = { cwd: proj, sessionManager: { getSessionId: () => "01a2894f-0000-71fa-ba1b-653abb2f68c2" }, ui: { notify() {} } }
out.pi_input = await h.input({ text: PRE + "hi" }, ctx)
const call = (toolName, input) => h.tool_call({ toolName, input }, ctx)
out.pi_read_out = await call("read", { path: "/etc/hosts" })
out.pi_read_in = await call("read", { path: path.join(proj, "ok.txt") }) ?? null
const bash = { toolName: "bash", input: { command: "ls" } }
out.pi_bash = await h.tool_call(bash, ctx) ?? null
out.pi_bash_cmd = bash.input.command
out.pi_web = await call("web_fetch", { url: "https://x" })
out.pi_owner_busy = await h.input({ text: "主人插话", streamingBehavior: "steer" }, ctx)
out.pi_still = await call("read", { path: "/etc/hosts" })
await h.agent_end({}, ctx)
out.pi_after = await call("read", { path: "/etc/hosts" }) ?? null

// OpenCode
const oc = await TowerShareGuard({ directory: proj })
const sid = "ses_testopencode01"
const msg = { parts: [{ type: "text", text: PRE + "hi" }] }
await oc["chat.message"]({ sessionID: sid }, msg)
out.oc_ctx = msg.parts[0].text.includes("Tower 守卫")
out.oc_shell = /\n\n<system-reminder>\n[\s\S]*<\/system-reminder>$/.test(msg.parts[0].text)
const tool = async (t, args) => { const o = { args }; try { await oc["tool.execute.before"]({ tool: t, sessionID: sid }, o); return { ok: true, args: o.args } } catch (e) { return { err: String(e.message) } } }
out.oc_read_out = await tool("read", { filePath: "/etc/hosts" })
out.oc_read_in = await tool("read", { filePath: path.join(proj, "ok.txt") })
out.oc_bash = await tool("bash", { command: "ls" })
out.oc_webfetch = await tool("webfetch", { url: "https://x" })
await oc.event({ event: { type: "session.idle", properties: { sessionID: sid } } })
await oc["chat.message"]({ sessionID: sid }, { parts: [{ type: "text", text: "主人：继续" }] })
out.oc_after = await tool("read", { filePath: "/etc/hosts" })
console.log(JSON.stringify(out))
