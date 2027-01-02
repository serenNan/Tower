// Tower 分享沙箱守卫（Pi / DeepSeek 会话）：把 Pi 的输入与工具事件翻成 Claude 钩子格式，交给同一份 guard/hook.py 判定。
// 安装：python3 -m tower_plugins.share.guard.install install（软链到 ~/.pi/agent/extensions/）。
// 热路径：工具事件先看状态文件在不在，不在直接放行，不起 python。守卫出错时：访客轮一律拦下。
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fs.realpathSync(fileURLToPath(import.meta.url)));
const HOOK = path.join(HERE, "..", "hook.py");
const MAIN = path.resolve(HERE, "..", "..", "..", "..").replace(/\/\.claude\/worktrees\/[^/]+$/, "");
const STATE_DIR = () => process.env.TOWER_SHARE_GUARD_DIR || path.join(MAIN, ".local", "share-guard");
const PY = process.env.TOWER_PYTHON || (fs.existsSync("/opt/homebrew/bin/python3") ? "/opt/homebrew/bin/python3" : "python3");
// Pi 工具名 -> (Claude 工具名, 路径字段)
const TOOLS = { bash: ["Bash", null], read: ["Read", "path"], write: ["Write", "path"], edit: ["Edit", "path"],
  ls: ["LS", "path"], grep: ["Grep", "path"], find: ["Glob", "path"] };

function run(event, payload) {
  const r = spawnSync(PY, [HOOK, event], { input: JSON.stringify(payload), encoding: "utf8", timeout: 20000 });
  if (r.error || r.status !== 0) throw new Error(`守卫退出 ${r.status ?? r.error?.code}`);
  const out = (r.stdout || "").trim();
  return out ? JSON.parse(out) : null;
}

function armed(sid) {
  if (process.env.TOWER_SHARE_GUARD_STICKY) return true;
  try { return fs.existsSync(path.join(STATE_DIR(), `${sid}.json`)); } catch { return true; }
}

export default function (pi) {
  pi.on("session_start", (_e, ctx) => {
    try { run("start", { session_id: ctx?.sessionManager?.getSessionId?.() || "" }); } catch {}
  });

  pi.on("input", (event, ctx) => {
    const text = event?.text || "";
    const sid = ctx?.sessionManager?.getSessionId?.() || "";
    try {
      // 插队/中途插话（streamingBehavior 有值）：会话正忙，主人消息要等这一轮结束才恢复权限
      const o = run("prompt", { session_id: sid, cwd: ctx?.cwd || process.cwd(), prompt: text, busy: !!event?.streamingBehavior });
      if (o?.decision === "block") {
        ctx?.ui?.notify?.(o.reason || "沙箱守卫拦下了这条消息", "error");
        return { action: "handled" };
      }
      const add = o?.hookSpecificOutput?.additionalContext;
      return add ? { action: "transform", text: `${text}\n\n<system-reminder>\n${add}\n</system-reminder>` } : { action: "continue" };
    } catch {
      if (process.env.TOWER_SHARE_GUARD_STICKY || text.includes("[外部访客·沙箱")) return { action: "handled" };
      return { action: "continue" };
    }
  });

  pi.on("agent_end", (_e, ctx) => {
    const sid = ctx?.sessionManager?.getSessionId?.() || "";
    if (!armed(sid)) return;
    try { run("stop", { session_id: sid }); } catch {}
  });

  pi.on("tool_call", (event, ctx) => {
    const sid = ctx?.sessionManager?.getSessionId?.() || "";
    if (!armed(sid)) return undefined;
    const [name, field] = TOOLS[event.toolName] || [event.toolName, null];
    const input = { ...(event.input || {}) };
    if (field) input.file_path = input[field];
    try {
      const o = run("tool", { session_id: sid, cwd: ctx?.cwd || process.cwd(), tool_name: name, tool_input: input })?.hookSpecificOutput;
      if (!o) return undefined;
      if (o.permissionDecision === "deny") return { block: true, reason: o.permissionDecisionReason || "沙箱分享：已拒绝" };
      if (o.updatedInput?.command && event.toolName === "bash") event.input.command = o.updatedInput.command;
      else if (o.updatedInput) return { block: true, reason: "沙箱分享：无法改写这个工具，已拒绝" };
      return undefined;
    } catch (e) {
      return { block: true, reason: `沙箱分享：守卫出错已拒绝（${e?.message || e}）` };
    }
  });
}
