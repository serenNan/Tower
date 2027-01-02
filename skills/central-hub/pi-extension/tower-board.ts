// pi 一轮结束时把会话交给 Tower：写看板的「在等你」，并通知登记的组长（auto_notify）。
// 安装：ln -s <本文件> ~/.pi/agent/extensions/tower-board.ts
// TOWER_BOARD_SCRIPT / TOWER_PYTHON 可覆盖入口；任何失败都不影响 pi 本身。
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export default function (pi) {
  let root = false;

  pi.on("session_start", (_event, ctx) => {
    root = ctx?.mode === "tui"; // 只管终端里的主会话，print/RPC 模式不上看板
  });

  pi.on("agent_settled", (_event, ctx) => {
    try {
      if (!root || ctx?.isIdle?.() !== true) return;
      const id = ctx?.sessionManager?.getSessionId?.();
      const file = ctx?.sessionManager?.getSessionFile?.();
      if (!id || !file) return;
      const here = path.dirname(fs.realpathSync(fileURLToPath(import.meta.url)));
      const script = process.env.TOWER_BOARD_SCRIPT || path.join(here, "..", "scripts", "board_status.py");
      const child = spawn(process.env.TOWER_PYTHON || "python3", [script, "--from-pi"], {
        stdio: ["pipe", "ignore", "ignore"], detached: true,
      });
      child.on("error", () => {});
      child.stdin.on("error", () => {}); // python 没起来时写 stdin 会报 EPIPE
      child.stdin.end(JSON.stringify({
        session_id: id, session_file: file, cwd: ctx?.cwd || process.cwd(),
      }));
      child.unref();
    } catch {}
  });
}
