import fs from "node:fs";
import path from "node:path";

// OpenCode session.idle forwards the last assistant text to Tower's board writer.
// session_id is the board key; TOWER_BOARD_SCRIPT / TOWER_PYTHON override its entrypoint.
export default async ({ client, directory }) => ({
  event: async ({ event }) => {
    try {
      if (event.type !== "session.idle") return;
      const id = event.properties.sessionID;
      const { data: session } = await client.session.get({ path: { id } });
      if (!session || session.parentID) return;
      const { data: messages } = await client.session.messages({
        path: { id }, query: { limit: 20 },
      });
      for (const { info, parts } of [...(messages || [])].reverse()) {
        if (info.role !== "assistant") continue;
        const text = (parts || [])
          .filter((part) => part.type === "text" && !part.synthetic && !part.ignored)
          .map((part) => part.text || "").join("\n").trim();
        if (!text) continue;
        const payload = {
          session_id: id,
          cwd: info.path?.cwd || directory,
          pane_id: process.env.HERDR_PANE_ID || "",
          text,
          model: info.modelID,
        };
        const scripts = path.join(
          path.dirname(fs.realpathSync(import.meta.filename)), "..", "scripts",
        );
        const script = process.env.TOWER_BOARD_SCRIPT || path.join(scripts, "board_status.py");
        const child = Bun.spawn([process.env.TOWER_PYTHON || "python3", script, "--from-opencode"], {
          stdin: new Blob([JSON.stringify(payload)]),
          stdout: "ignore", stderr: "ignore", timeout: 5000,
        });
        await child.exited;
        // Same idle trigger also drains NOTIFY lines; failure never affects the board write.
        const notify = process.env.TOWER_NOTIFY_SCRIPT || path.join(scripts, "auto_notify.py");
        const sent = Bun.spawn([process.env.TOWER_PYTHON || "python3", notify], {
          stdin: new Blob([JSON.stringify({ ...payload, repo: info.path?.cwd || directory })]),
          stdout: "ignore", stderr: "ignore", timeout: 30000,
        });
        await sent.exited;
        return;
      }
    } catch {}
  },
});
