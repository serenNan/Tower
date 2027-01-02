// 旧位置转接：已软链到 ~/.pi/agent/extensions/ 的路径仍指向此处。
// 新位置缺失时退回内置兜底：不让 Pi 扩展加载失败，普通轮放行，访客/沙箱轮拒绝，主人发话在轮结束后解除非 sticky 访客状态。
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fs.realpathSync(fileURLToPath(import.meta.url)));
const ROOT = path.resolve(HERE, "..", "..", "..", "..", "..", "..");
const TARGET = path.join(ROOT, "tower_plugins", "share", "guard", "agents", "pi-share-guard.ts");
const MAIN = ROOT.replace(/\/\.claude\/worktrees\/[^/]+$/, "");
const STATE_DIR = () => process.env.TOWER_SHARE_GUARD_DIR || path.join(MAIN, ".local", "share-guard");
const SID_RE = /^[A-Za-z0-9_-]{8,80}$/;
const STALE = 1800;

function armed(sid) {
  if (process.env.TOWER_SHARE_GUARD_STICKY) return true;
  if (!SID_RE.test(sid || "")) return false;
  try { return fs.existsSync(path.join(STATE_DIR(), `${sid}.json`)); } catch { return true; }
}

function writeState(f, st) {
  const tmp = `${f}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(st), { mode: 0o600 });
  fs.renameSync(tmp, f);
}

function disarmOwner(sid, isBusy) {
  if (process.env.TOWER_SHARE_GUARD_STICKY || !SID_RE.test(sid || "")) return;
  const f = path.join(STATE_DIR(), `${sid}.json`);
  try {
    const st = JSON.parse(fs.readFileSync(f, "utf8"));
    if (!st || typeof st !== "object" || st.sticky) return;
    let busy = Boolean(isBusy);
    if (st.active_at !== undefined && st.active_at !== null) {
      if (typeof st.active_at !== "number") return;
      if (Date.now() / 1000 - st.active_at < STALE) busy = true;
    }
    if (busy) writeState(f, { ...st, pending_disarm: true });
    else fs.unlinkSync(f);
  } catch {}
}

function turnEnd(sid) {
  if (process.env.TOWER_SHARE_GUARD_STICKY || !SID_RE.test(sid || "")) return;
  const f = path.join(STATE_DIR(), `${sid}.json`);
  try {
    const st = JSON.parse(fs.readFileSync(f, "utf8"));
    if (!st || typeof st !== "object" || st.sticky) return;
    if (st.pending_disarm) fs.unlinkSync(f);
    else if ("active_at" in st) {
      const { active_at: _drop, ...rest } = st;
      writeState(f, rest);
    }
  } catch {}
}

const loaded = fs.existsSync(TARGET) ? (await import(pathToFileURL(TARGET).href)).default : null;

export default function (pi) {
  if (loaded) return loaded(pi);
  pi.on("input", (event, ctx) => {
    const text = typeof event?.text === "string" ? event.text : "";
    const sid = ctx?.sessionManager?.getSessionId?.() || "";
    if (process.env.TOWER_SHARE_GUARD_STICKY || text.includes("[外部访客·沙箱")) {
      ctx?.ui?.notify?.("沙箱分享：分享插件缺失，已拦下这条访客消息", "error");
      return { action: "handled" };
    }
    if (text.trim() && !text.trimStart().startsWith("[外部访客] ")) {
      disarmOwner(sid, Boolean(event?.streamingBehavior));
    }
    return { action: "continue" };
  });
  pi.on("agent_end", (_e, ctx) => {
    turnEnd(ctx?.sessionManager?.getSessionId?.() || "");
  });
  pi.on("tool_call", (_event, ctx) => {
    const sid = ctx?.sessionManager?.getSessionId?.() || "";
    if (armed(sid)) return { block: true, reason: "沙箱分享：分享插件缺失，已拒绝本次工具调用" };
    return undefined;
  });
}
