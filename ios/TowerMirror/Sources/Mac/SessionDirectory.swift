import Foundation

/// 管家页给的会话名单，内置浏览器靠它核对「哪个窗格是哪个会话」。
struct SessionDirectory: Decodable {
    struct Row: Decodable {
        let pane: String
        let sid: String
    }
    struct Payload: Decodable {
        let view: SessionDirectory
    }
    let session: Row?
    let candidates: [Row]
}
