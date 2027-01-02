// Tower 分享沙箱守卫（OpenCode 会话）：把 OpenCode 的消息与工具事件翻成 Claude 钩子格式，交给同一份 guard/hook.py 判定。
// 安装：python3 -m tower_plugins.share.guard.install install（写进 ~/.config/opencode/opencode.json 的 plugin 列表）。
// 热路径：工具事件先看状态文件在不在，不在直接放行，不起 python。守卫出错时：访客轮一律拦下（抛错即拒绝）。
import { spawnSync } from "node:child_process"
import fs from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"

const HERE = path.dirname(fs.realpathSync(fileURLToPath(import.meta.url)))
const HOOK = path.join(HERE, "..", "hook.py")
const MAIN = path.resolve(HERE, "..", "..", "..", "..").replace(/\/\.claude\/worktrees\/[^/]+$/, "")
const STATE_DIR = () => process.env.TOWER_SHARE_GUARD_DIR || path.join(MAIN, ".local", "share-guard")
const PY = process.env.TOWER_PYTHON || (fs.existsSync("/opt/homebrew/bin/python3") ? "/opt/homebrew/bin/python3" : "python3")
// OpenCode 工具名 -> (Claude 工具名, 路径字段)
const TOOLS = { bash: ["Bash", null], read: ["Read", "filePath"], write: ["Write", "filePath"], edit: ["Edit", "filePath"],
  list: ["LS", "path"], glob: ["Glob", "path"], grep: ["Grep", "path"], todowrite: ["TodoWrite", null], todoread: ["TodoWrite", null] }

function run(event, payload) {
  const r = spawnSync(PY, [HOOK, event], { input: JSON.stringify(payload), encoding: "utf8", timeout: 20000 })
  if (r.error || r.status !== 0) throw new Error(`守卫退出 ${r.status ?? r.error?.code}`)
  const out = (r.stdout || "").trim()
  return out ? JSON.parse(out) : null
}

function armed(sid) {
  if (process.env.TOWER_SHARE_GUARD_STICKY) return true
  try { return fs.existsSync(path.join(STATE_DIR(), `${sid}.json`)) } catch { return true }
}

const busy = new Set() // 正在跑的会话：主人中途插话时，恢复权限要等这一轮结束（session.idle）

export const TowerShareGuard = async ({ directory }) => ({
  event: async ({ event }) => {
    const p = event?.properties || {}
    if (event?.type === "session.created") {
      try { run("start", { session_id: p.info?.id || "" }) } catch {}
    } else if (event?.type === "session.status") {
      const sid = p.sessionID || ""
      if (p.status?.type === "idle") busy.delete(sid)
      else if (p.status?.type) busy.add(sid)
    } else if (event?.type === "session.idle") {
      const sid = p.sessionID || ""
      busy.delete(sid)
      if (armed(sid)) { try { run("stop", { session_id: sid }) } catch {} }
    }
  },

  "chat.message": async (input, output) => {
    const parts = (output?.parts || []).filter((p) => p?.type === "text")
    const text = parts.map((p) => p.text || "").join("\n")
    let o
    try {
      o = run("prompt", { session_id: input.sessionID, cwd: directory, prompt: text, busy: busy.has(input.sessionID) })
    } catch (e) {
      if (process.env.TOWER_SHARE_GUARD_STICKY || text.includes("[外部访客·沙箱")) throw new Error("沙箱分享守卫没能启用，这条访客消息已拦下")
      return
    }
    if (o?.decision === "block") throw new Error(o.reason || "沙箱守卫拦下了这条消息")
    const add = o?.hookSpecificOutput?.additionalContext
    if (add && parts.length) parts[parts.length - 1].text = `${parts[parts.length - 1].text}\n\n<system-reminder>\n${add}\n</system-reminder>`
  },

  "tool.execute.before": async (input, output) => {
    busy.add(input.sessionID)
    const sid = input.sessionID
    if (!armed(sid)) return
    const [name, field] = TOOLS[input.tool] || [input.tool, null]
    const args = { ...(output.args || {}) }
    if (field) args.file_path = args[field]
    let o
    try {
      o = run("tool", { session_id: sid, cwd: directory, tool_name: name, tool_input: args })?.hookSpecificOutput
    } catch (e) {
      throw new Error(`沙箱分享：守卫出错已拒绝（${e?.message || e}）`)
    }
    if (!o) return
    if (o.permissionDecision === "deny") throw new Error(o.permissionDecisionReason || "沙箱分享：已拒绝")
    if (o.updatedInput?.command && input.tool === "bash") output.args.command = o.updatedInput.command
    else if (o.updatedInput) throw new Error("沙箱分享：无法改写这个工具，已拒绝")
  },
})
