#if TOWER_CHROMIUM
import Foundation

/// 停用之后：说清原因，会话 AI 再来时就地问用户要不要恢复。只有用户真点才恢复，会话 AI 没有任何动作能走到这里。
extension BrowserAgentControl {
    func stoppedReason(_ pane: String) -> String {
        let why = panel?.store.agentStop(pane)?.reason() ?? "用户收回了控制，或这个窗口换了会话"
        return "AI 操作已停用：\(why)。要用户点聊天里或网页上方的「允许」才能继续"
    }

    /// 停用期间会话 AI 又来了。
    func wants(_ pane: String) {
        guard let panel, !locked(), panel.store.agentPaused(pane), asks[pane] == nil else { return }
        let tab = selections[pane]?.state.selectedID ?? UUID()
        asks[pane] = BrowserActivity(pane: pane, tab: tab, host: "")
        refresh()
    }

    func consentPayload(for pane: String) -> [String: Any]? {
        guard let ask = asks[pane], let panel, panel.store.agentPaused(pane), let sid = sessions[pane]?.sid else { return nil }
        return ["pane": pane, "sid": sid, "id": ask.id.uuidString, "host": "", "message": "", "finished": false,
                "consent": hint(pane), "userId": ask.userId, "replyId": ask.replyId, "sendId": ask.sendId]
    }

    /// 聊天卡片和网页上方的「允许」「不用」。
    func answer(_ pane: String, id: UUID, allow yes: Bool) {
        guard asks[pane]?.id == id else { return }
        if yes { allow(pane) } else { asks[pane] = nil; refresh() }
    }

    func allow(_ pane: String) {
        guard let panel, panel.store.agentPaused(pane) else { return }
        panel.store.pauseAgent(false, for: pane)
        asks[pane] = nil
        sessions[pane]?.stop()
        observe(pane)
        refresh()
    }

    /// 网页上方那一行，跟着当前显示的会话走。
    func showConsent(_ pane: String) {
        guard let row = panel?.controls.consent else { return }
        guard let ask = asks[pane], panel?.store.agentPaused(pane) == true else { row.clear(); return }
        row.onLogin = { [weak self] in self?.answer(pane, id: ask.id, allow: true) }
        row.onDismiss = { [weak self] in self?.answer(pane, id: ask.id, allow: false) }
        row.showPrompt("会话 AI 想继续操作网页，\(hint(pane))", enabled: true, button: "允许", dismiss: "不用")
    }

    private func hint(_ pane: String) -> String { panel?.store.agentStop(pane)?.hint() ?? "控制已停用" }
}
#endif
