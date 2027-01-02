// 旧位置转接：已写进 ~/.config/opencode/opencode.json 的插件路径仍指向此处。
// 新位置缺失时退回内置兜底：不让 OpenCode 插件加载失败，普通轮放行，访客/沙箱轮拒绝，主人发话在轮结束后解除非 sticky 访客状态。
import fs from "node:fs"
import path from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"

const HERE = path.dirname(fs.realpathSync(fileURLToPath(import.meta.url)))
const ROOT = path.resolve(HERE, "..", "..", "..", "..", "..", "..")
const TARGET = path.join(ROOT, "tower_plugins", "share", "guard", "agents", "opencode-share-guard.js")
const MAIN = ROOT.replace(/\/\.claude\/worktrees\/[^/]+$/, "")
const STATE_DIR = () => process.env.TOWER_SHARE_GUARD_DIR || path.join(MAIN, ".local", "share-guard")
const SID_RE = /^[A-Za-z0-9_-]{8,80}$/
const STALE = 1800

function armed(sid) {
  if (process.env.TOWER_SHARE_GUARD_STICKY) return true
  if (!SID_RE.test(sid || "")) return false
  try { return fs.existsSync(path.join(STATE_DIR(), `${sid}.json`)) } catch { return true }
}

function writeState(f, st) {
  const tmp = `${f}.${process.pid}.tmp`
  fs.writeFileSync(tmp, JSON.stringify(st), { mode: 0o600 })
  fs.renameSync(tmp, f)
}

function disarmOwner(sid, isBusy) {
  if (process.env.TOWER_SHARE_GUARD_STICKY || !SID_RE.test(sid || "")) return
  const f = path.join(STATE_DIR(), `${sid}.json`)
  try {
    const st = JSON.parse(fs.readFileSync(f, "utf8"))
    if (!st || typeof st !== "object" || st.sticky) return
    let busy = Boolean(isBusy)
    if (st.active_at !== undefined && st.active_at !== null) {
      if (typeof st.active_at !== "number") return
      if (Date.now() / 1000 - st.active_at < STALE) busy = true
    }
    if (busy) writeState(f, { ...st, pending_disarm: true })
    else fs.unlinkSync(f)
  } catch {}
}

function turnEnd(sid) {
  if (process.env.TOWER_SHARE_GUARD_STICKY || !SID_RE.test(sid || "")) return
  const f = path.join(STATE_DIR(), `${sid}.json`)
  try {
    const st = JSON.parse(fs.readFileSync(f, "utf8"))
    if (!st || typeof st !== "object" || st.sticky) return
    if (st.pending_disarm) fs.unlinkSync(f)
    else if ("active_at" in st) {
      const { active_at: _drop, ...rest } = st
      writeState(f, rest)
    }
  } catch {}
}

export const TowerShareGuard = async (ctx) => {
  if (fs.existsSync(TARGET)) {
    const mod = await import(pathToFileURL(TARGET).href)
    return mod.TowerShareGuard(ctx)
  }
  const busy = new Set()
  return {
    event: async ({ event }) => {
      const p = event?.properties || {}
      if (event?.type === "session.status") {
        const sid = p.sessionID || ""
        if (p.status?.type === "idle") busy.delete(sid)
        else if (p.status?.type) busy.add(sid)
      } else if (event?.type === "session.idle") {
        const sid = p.sessionID || ""
        busy.delete(sid)
        turnEnd(sid)
      }
    },
    "chat.message": async (input, output) => {
      const text = (output?.parts || []).filter((p) => p?.type === "text").map((p) => p.text || "").join("\n")
      if (process.env.TOWER_SHARE_GUARD_STICKY || text.includes("[外部访客·沙箱")) {
        throw new Error("沙箱分享：分享插件缺失，已拦下这条访客消息")
      }
      if (text.trim() && !text.trimStart().startsWith("[外部访客] ")) {
        disarmOwner(input?.sessionID || "", busy.has(input?.sessionID || ""))
      }
    },
    "tool.execute.before": async (input) => {
      if (input?.sessionID) busy.add(input.sessionID)
      if (armed(input?.sessionID || "")) throw new Error("沙箱分享：分享插件缺失，已拒绝本次工具调用")
    },
  }
}
