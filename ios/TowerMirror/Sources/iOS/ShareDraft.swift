import WebKit
import UniformTypeIdentifiers

@MainActor
enum ShareDraft {
    struct Target: Identifiable {
        let id: String
        let name: String
        let page: URL
    }

    enum Issue: LocalizedError {
        case select, changed
        var errorDescription: String? {
            switch self {
            case .select: return "请先选择一个可添加附件的会话。"
            case .changed: return "没有确认加入草稿，请核对当前会话和已有附件后再试。"
            }
        }
    }

    private static let world = WKContentWorld.world(name: "TowerDraftImport")
    private static let check = """
    const main = document.querySelector('#main:not(.busy)'), form = main?.querySelector('#say');
    const input = form?.querySelector('#fil[type=file]'), cards = main?.querySelector('#atts');
    const pane = main?.dataset.pid, plus = form?.querySelector('#plus');
    if (!pane || location.pathname !== '/s/' + encodeURIComponent(pane) && location.pathname !== '/s/' + pane ||
        !input || input.disabled || !cards || !plus || plus.disabled || plus.hidden || !document.querySelector('#sidelist') ||
        document.body.matches('.emb,.sheet') || form.dataset.canAttach === '0' ||
        !form.querySelector('#txt:not([disabled]):not([readonly])')) return false;
    """

    static func sessions(_ web: WKWebView) async throws -> [ShareSession] {
        let script = """
        const list = document.querySelector('.side #sidelist') || document.querySelector('#sidelist');
        if (!list || document.body.matches('.emb,.sheet') || !/^\\/s(\\/|$)/.test(location.pathname)) return null;
        const rows = new Map();
        for (const node of list.querySelectorAll('a[data-pid][data-share-key],.subw[data-sub][data-share-key]')) {
            const row=node.closest('.pr'), pane=node.dataset.sub || node.dataset.pid;
            const name=node.dataset.subName || [node.querySelector('.row-id'),node.querySelector('.nm')]
                .map(item=>item?.textContent.trim()).filter(Boolean).join(' ');
            if (!row || !pane || !name || rows.has(pane)) continue;
            rows.set(pane,{pane,name,key:node.dataset.shareKey,origin:location.origin,
                pinned:!node.dataset.sub && row.classList.contains('pinned'),recent:Number(row.dataset.mt)||0});
        }
        return JSON.stringify([...rows.values()]);
        """
        guard let text = try await web.callAsyncJavaScript(script, arguments: [:], in: nil, contentWorld: world) as? String
        else { throw Issue.select }
        return try JSONDecoder().decode([ShareSession].self, from: Data(text.utf8))
    }

    static func select(_ session: ShareSession, in web: WKWebView) async throws {
        let script = """
        if (location.origin !== origin) return false;
        const node=Array.from(document.querySelectorAll('#sidelist [data-share-key]')).find(item=>
            (item.dataset.pid || item.dataset.sub)===pane && item.dataset.shareKey===key);
        if (!node) return false;
        if (document.querySelector('#main')?.dataset.pid !== pane) node.click();
        return true;
        """
        let args = ["origin":session.origin, "pane":session.pane, "key":session.key]
        guard try await web.callAsyncJavaScript(script, arguments: args, in: nil, contentWorld: world) as? Bool == true
        else { throw Issue.changed }
    }

    static func target(_ web: WKWebView, expected: ShareSession? = nil) async throws -> Target {
        guard let page = web.url, ["http", "https"].contains(page.scheme), page.path.hasPrefix("/s/") else { throw Issue.select }
        let id = UUID().uuidString
        let script = check + """

        const identity = main.querySelector('#chat')?.dataset.sendIdentity;
        if (key && (identity !== key || location.origin !== origin || pane !== selected)) return false;
        window.pendingDraft = {id, input, pane, href:location.href, token:form.dataset.tok, identity};
        return main.querySelector('.head .nm')?.textContent.trim() || pane;
        """
        let args = ["id":id, "key":expected?.key ?? "", "origin":expected?.origin ?? "", "selected":expected?.pane ?? ""]
        guard let name = try await web.callAsyncJavaScript(script, arguments: args, in: nil, contentWorld: world) as? String,
              web.url == page else { throw Issue.select }
        return Target(id: id, name: name, page: page)
    }

    static func attach(_ bytes: Data, file: URL, target: Target, web: WKWebView) async throws -> Bool {
        guard web.url == target.page, (1...ShareInbox.limit).contains(bytes.count) else { return false }
        let script = check + """

        const prior = window.pendingDraft;
        if (!prior || prior.id !== id || prior.input !== input || prior.pane !== pane ||
            prior.href !== location.href || prior.token !== form.dataset.tok ||
            prior.identity !== main.querySelector('#chat')?.dataset.sendIdentity) return false;
        delete window.pendingDraft;
        const transfer = new DataTransfer(), before = cards.querySelectorAll('.att').length;
        const binary = atob(payload), bytes = new Uint8Array(binary.length);
        for (let index=0; index<bytes.length; index++) bytes[index] = binary.charCodeAt(index);
        transfer.items.add(new File([bytes], filename, {type:mime}));
        input.files = transfer.files;
        input.dispatchEvent(new Event('change', {bubbles:true}));
        input.value = '';
        return cards.querySelectorAll('.att').length === before + 1;
        """
        let mime = UTType(filenameExtension: file.pathExtension)?.preferredMIMEType ?? "application/octet-stream"
        let args = ["id": target.id, "filename": file.lastPathComponent, "mime": mime, "payload": bytes.base64EncodedString()]
        return try await web.callAsyncJavaScript(script, arguments: args, in: nil, contentWorld: world) as? Bool == true
    }
}
