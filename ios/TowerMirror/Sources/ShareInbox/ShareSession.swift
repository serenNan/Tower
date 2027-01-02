import SwiftUI

struct ShareSession: Codable, Identifiable, Equatable {
    let pane: String
    let name: String
    let key: String
    let origin: String
    let pinned: Bool
    let recent: Int
    var id: String { key }

    static func filtered(_ rows: [Self], query: String) -> [Self] {
        let term = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return rows.filter {
            term.isEmpty || $0.name.localizedCaseInsensitiveContains(term) || $0.pane.localizedCaseInsensitiveContains(term)
        }.sorted {
            if $0.pinned != $1.pinned { return $0.pinned }
            if $0.recent != $1.recent { return $0.recent > $1.recent }
            return $0.pane < $1.pane
        }
    }
}

struct ShareDirectory: Codable {
    let date: Date
    let sessions: [ShareSession]
    let protected: Bool

    static func read(from queue: ShareInbox) throws -> Self {
        let data = try Data(contentsOf: queue.root.appendingPathComponent("sessions.json"))
        let result = try JSONDecoder().decode(Self.self, from: data)
        guard (-86400...0).contains(result.date.timeIntervalSinceNow) else { throw ShareInbox.Failure.invalid }
        return result
    }

    func save(to queue: ShareInbox) throws {
        let file = queue.root.appendingPathComponent("sessions.json")
        try JSONEncoder().encode(self).write(to: file, options: [.atomic, .completeFileProtection])
    }
}

struct SharePicker: View {
    let filename: String
    let sessions: [ShareSession]
    let choose: (ShareSession?) -> Void
    let cancel: () -> Void
    @State private var query = ""
    @State private var submitted = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Label(filename, systemImage: "paperclip").lineLimit(2).truncationMode(.middle)
                    Text("只加入草稿，不会发送").font(.caption).foregroundStyle(.secondary)
                }
                let visible = ShareSession.filtered(sessions, query: query)
                if visible.isEmpty {
                    Text(sessions.isEmpty ? "暂无会话，请回 Tower 打开会话列表。" : "没有匹配的会话")
                        .foregroundStyle(.secondary)
                }
                ForEach(visible) { session in
                    Button {
                        submitted = true
                        choose(session)
                    } label: {
                        HStack {
                            VStack(alignment: .leading, spacing: 4) {
                                Text(session.name).foregroundStyle(.primary).lineLimit(2)
                                Text(session.pane).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            if session.pinned { Image(systemName: "pin.fill").accessibilityLabel("置顶") }
                        }.frame(minHeight: 44).contentShape(Rectangle())
                    }.buttonStyle(.plain)
                }
                Button("稍后在 Tower 选择") { submitted = true; choose(nil) }
            }
            .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "搜索会话或编号")
            .navigationTitle("选择会话").navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("取消", action: cancel) } }
            .disabled(submitted)
        }
    }
}
