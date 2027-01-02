// pi 干活中提醒：多步活没调 todo_write 时，第 3 次工具调用后往工具结果里附一句提醒（每轮一次）。
// 判定与三家共用 skills/central-hub/scripts/todo_nudge.py；真人输入（input 事件）清零计数。
// 安装：ln -s <本文件> ~/.pi/agent/extensions/todo-nudge.ts
// TOWER_TODO_NUDGE_SCRIPT / TOWER_PYTHON 可覆盖入口；任何失败都不影响 pi 本身。
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

export default function (pi) {
  const here = path.dirname(fileURLToPath(import.meta.url));
  const script = () =>
    process.env.TOWER_TODO_NUDGE_SCRIPT ||
    path.join(here, "..", "scripts", "todo_nudge.py");

  // 返回该附的提醒文本；不需要或出错返回空串。
  const run = (args) => {
    try {
      return execFileSync(process.env.TOWER_PYTHON || "python3",
        [script(), "--host", "pi", ...args],
        { encoding: "utf8", timeout: 5000, stdio: ["ignore", "pipe", "ignore"] }).trim();
    } catch {
      return "";
    }
  };

  pi.on("input", async (event, ctx) => {
    try {
      if (event?.source === "extension") return; // 扩展自己注入的消息不算新的一轮
      const id = ctx?.sessionManager?.getSessionId?.() || "";
      if (id) run(["--event", "prompt", "--session", id]);
    } catch {}
  });

  pi.on("tool_result", async (event, ctx) => {
    try {
      if (!event?.toolName) return;
      const id = ctx?.sessionManager?.getSessionId?.() || "";
      const text = run(["--event", "tool", "--session", id, "--tool", event.toolName]);
      if (!text) return;
      const content = Array.isArray(event.content) ? event.content : [];
      // 一并回传 structuredContent：只改 content 会把它丢掉（pi 的 tool_result 规则）
      return { content: [...content, { type: "text", text }], structuredContent: event.structuredContent };
    } catch {}
  });
}
