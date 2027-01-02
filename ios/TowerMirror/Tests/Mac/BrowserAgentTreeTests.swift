#if os(macOS)
import XCTest
@testable import TowerMac

final class BrowserAgentTreeTests: XCTestCase {
    private func node(_ id: Int, _ role: String, _ name: String = "", parent: Int? = nil, children: [Int] = [],
                      value: Any? = nil, ignored: Bool = false, states: [String: Any] = [:]) -> [String: Any] {
        var out: [String: Any] = ["nodeId": "\(id)", "ignored": ignored, "backendDOMNodeId": id * 10,
                                  "role": ["value": role], "name": ["value": name], "childIds": children.map(String.init),
                                  "properties": states.map { ["name": $0.key, "value": ["value": $0.value]] }]
        if let parent { out["parentId"] = "\(parent)" }
        if let value { out["value"] = ["value": value] }
        return out
    }

    func testKeepsDocumentOrderValuesAndStates() {
        let tree = BrowserAgentTree([
            node(1, "RootWebArea", "页", children: [2, 5, 6]),
            node(5, "spinbutton", "件数", parent: 1, value: 12, states: ["readonly": true, "invalid": "true"]),
            node(2, "generic", parent: 1, children: [3], ignored: true),
            node(3, "StaticText", "标题", parent: 2, children: [4]), node(4, "InlineTextBox", "标题", parent: 3),
            node(6, "checkbox", "同意", parent: 1, states: ["checked": "false", "disabled": false]),
        ])
        XCTAssertEqual(tree.items.map(\.name), ["标题", "件数", "同意"])
        XCTAssertEqual(tree.items[1].value, "12")
        XCTAssertEqual(tree.items[1].states["readonly"] as? Bool, true)
        XCTAssertEqual(tree.items[1].states["invalid"] as? Bool, true)
        XCTAssertEqual(tree.items[2].states["checked"] as? Bool, false)
        XCTAssertNil(tree.items[2].states["disabled"])
        XCTAssertEqual(tree.items[1].node, 50)
    }

    func testFieldTextNeverBecomesPlainText() {
        let tree = BrowserAgentTree([
            node(1, "RootWebArea", children: [2, 4]),
            node(2, "textbox", "验证码", parent: 1, children: [3], value: "123456"), node(3, "StaticText", "123456", parent: 2),
            node(4, "combobox", "收件码", parent: 1, children: [5, 6]), node(5, "StaticText", "654321", parent: 4),
            node(6, "textbox", "内层", parent: 4, children: [7]), node(7, "StaticText", "111111", parent: 6),
        ])
        XCTAssertEqual(tree.items.map(\.role), ["textbox", "combobox", "textbox"])
        XCTAssertFalse(tree.items.contains { $0.kind == .text })
    }

    func testEditableAreaWithoutRoleIsOneField() {
        let tree = BrowserAgentTree([
            node(1, "RootWebArea", children: [2, 4]),
            node(2, "generic", "短信验证码", parent: 1, children: [3], states: ["editable": "richtext"]),
            node(3, "StaticText", "123456", parent: 2, states: ["editable": "richtext"]),
            node(4, "combobox", "付款方式", parent: 1, children: [5], states: ["editable": "plaintext"]),
            node(5, "generic", parent: 4, states: ["editable": "plaintext"]),
        ])
        XCTAssertEqual(tree.items.map(\.name), ["短信验证码", "付款方式"])
        XCTAssertEqual(tree.items.map(\.role), ["textbox", "combobox"])
    }

    func testDropsLabelsNativeOptionsAndMergesSiblings() {
        let tree = BrowserAgentTree([
            node(1, "RootWebArea", children: [2, 4, 6, 8, 11]),
            node(2, "LabelText", parent: 1, children: [3]), node(3, "StaticText", "单位", parent: 2),
            node(4, "combobox", "单位", parent: 1, children: [5], value: "箱"),
            node(5, "MenuListPopup", parent: 4, children: [12]), node(12, "option", "托", parent: 5),
            node(6, "button", "保存", parent: 1, children: [7]), node(7, "StaticText", "保存", parent: 6),
            node(8, "paragraph", parent: 1, children: [9, 10]),
            node(9, "StaticText", "已", parent: 8), node(10, "StaticText", "保存草稿", parent: 8),
            node(11, "Iframe", "广告", parent: 1),
        ])
        XCTAssertEqual(tree.items.map(\.name), ["单位", "保存", "已 保存草稿"])
        XCTAssertEqual(tree.frames, 1)
    }

    /// 组件库给读屏用的选项是看不见的副本，紧跟着的同名文字才是能点的那个，丢了就选不中。
    func testKeepsVisibleTwinOfOption() {
        let tree = BrowserAgentTree([
            node(1, "RootWebArea", children: [2, 4]),
            node(2, "listbox", parent: 1, children: [3]), node(3, "option", "上海", parent: 2),
            node(4, "generic", parent: 1, children: [5]), node(5, "StaticText", "上海", parent: 4),
        ])
        XCTAssertEqual(tree.items.map(\.role), ["option", "text"])
    }

    func testDateIsOneField() {
        let tree = BrowserAgentTree([
            node(1, "RootWebArea", children: [2]), node(2, "Date", "开船日", parent: 1, children: [3], value: "2026-01-02"),
            node(3, "spinbutton", "Month", parent: 2, value: "01"),
        ])
        XCTAssertEqual(tree.items.map(\.role), ["date"])
        XCTAssertEqual(tree.items.first?.value, "2026-01-02")
    }

    func testDeepNestingDoesNotOverflow() {
        let depth = 60_000
        let raw = (1...depth).map { node($0, "generic", parent: $0 == 1 ? nil : $0 - 1, children: [$0 + 1], ignored: true) }
        XCTAssertEqual(BrowserAgentTree(raw + [node(depth + 1, "button", "底", parent: depth)]).items.map(\.name), ["底"])
    }

    func testKeysNeverTouchClipboard() {
        XCTAssertEqual(BrowserAgentKeys.parse("Shift+Tab")?.modifiers, 8)
        XCTAssertEqual(BrowserAgentKeys.parse("esc")?.key, "Escape")
        for text in ["Ctrl+A", "Command+A"] {
            XCTAssertEqual(BrowserAgentKeys.parse(text)?.commands, ["selectAll"])
            XCTAssertEqual(BrowserAgentKeys.parse(text)?.modifiers, 4)
        }
        for text in ["Command+C", "Command+V", "Ctrl+X", "Command+W", "a", "", "+", "Hyper+A", "Command+Shift+A"] {
            XCTAssertNil(BrowserAgentKeys.parse(text), text)
        }
        XCTAssertNil(BrowserAgentKeys.character("箱"))
        XCTAssertEqual(BrowserAgentKeys.character("A")?.modifiers, 8)
    }

    func testOnlyMoveAndCancelKeysAreHarmless() {
        for text in ["Tab", "Shift+Tab", "Escape"] { XCTAssertEqual(BrowserAgentKeys.parse(text)?.mode, "none", text) }
        for text in ["Enter", "Shift+Enter"] { XCTAssertEqual(BrowserAgentKeys.parse(text)?.mode, "enter", text) }
        for text in ["Backspace", "Delete", "Space", "Down", "Command+A", "Command+Z", "Home"] {
            XCTAssertEqual(BrowserAgentKeys.parse(text)?.mode, "edit", text)
        }
    }

    func testHidesEchoedSecrets() {
        XCTAssertEqual(BrowserAgentTree.hide("核对：123456，单号 9123", ["123456", "123"]), "核对：…，单号 9123")
        // 名称不提前截短，恰好跨过显示长度的验证码也要整段认出来。
        let long = String(repeating: "说明", count: 98) + "核对123456"
        XCTAssertEqual(BrowserAgentTree([node(1, "StaticText", long)]).items.first?.name, long)
        XCTAssertEqual(BrowserAgentTree.hide("安全码 123 件数 12", ["123", "12"]), "安全码 … 件数 12")
    }

    func testFindsClosedComponentsAndTheirFrames() {
        let strings = ["", "INPUT", "IFRAME", "DIV", "closed", "open", "#document", "role", "slider"]
        func document(_ ids: [Int], _ names: [Int], parents: [Int] = [], shadow: [(Int, Int)] = [], content: [(Int, Int)] = [], attributes: [[Int]] = []) -> [String: Any] {
            ["nodes": ["backendNodeId": ids, "nodeName": names, "parentIndex": parents, "attributes": attributes,
                       "shadowRootType": ["index": shadow.map(\.0), "value": shadow.map(\.1)],
                       "contentDocumentIndex": ["index": content.map(\.0), "value": content.map(\.1)]]]
        }
        let found = BrowserAgentTree.enclosed(["strings": strings, "documents": [
            document([10, 11, 12, 13, 14, 15], [6, 1, 1, 2, 2, 3], shadow: [(1, 5), (2, 4), (3, 4), (5, 4)], content: [(4, 1)],
                     attributes: [[], [], [], [], [], [7, 8]]),
            document([20, 21], [6, 2], content: [(1, 2)]),
            document([30, 31], [6, 1], shadow: [(1, 4)]),
        ]])
        XCTAssertEqual(found?.inputs, [12, 15])  // 开放组件由页面脚本处理；自绘滑块也算
        XCTAssertEqual(found?.frames, [13, 14])  // 封闭组件里的框架；套两层、里面另有封闭输入框的框架
        XCTAssertNil(BrowserAgentTree.enclosed([:]))
        // 封闭组件里再套开放组件：外面一层封闭，里面就都走不到；反过来不影响旁边的开放组件。
        let nested = BrowserAgentTree.enclosed(["strings": strings, "documents": [
            document([10, 11, 12, 13, 14], [6, 3, 3, 1, 1], parents: [-1, 0, 1, 2, 0], shadow: [(1, 4), (2, 5), (3, 5), (4, 5)]),
        ]])
        XCTAssertEqual(nested?.inputs, [13])
    }

    func testSelectedNeedsNewEvidence() {
        func took(_ option: String, _ was: [String], _ prior: [String], _ now: [String]) -> Bool {
            BrowserAgentTree.took(option, was: was, prior: prior, now: now)
        }
        XCTAssertTrue(took("上海港", ["", "请选择"], ["", "请选择"], ["", "上海港"]))
        XCTAssertTrue(took("SHANGHAI, CN", ["", ""], ["shang", ""], ["SHANGHAI, CN", ""]))
        XCTAssertTrue(took("上海", ["", "上海港"], ["", "上海港"], ["", "上海"]))
        // 搜索词原样留着、恢复成原来的选择、旧值里碰巧带着它、清空了，都不算选中。
        XCTAssertFalse(took("青岛港", ["", ""], ["青岛港", ""], ["青岛港", ""]))
        XCTAssertFalse(took("上海", ["上海港", ""], ["上海", ""], ["上海港", ""]))
        XCTAssertFalse(took("上海", ["", "上海港"], ["", "上海港"], ["", "上海港 必填"]))
        XCTAssertFalse(took("上海", ["", ""], ["上海", ""], ["", ""]))
        XCTAssertFalse(took("上海", [], [], []))
        XCTAssertFalse(took("上海", [""], [""], ["", "上海暂不可选"]))
        XCTAssertFalse(took("厦门港 CNXMN", ["", "港口"], ["", "港口"], ["", "港口", "厦门港", "暂不可选"]))
        XCTAssertFalse(took("厦门港", ["", "港口"], ["", "港口"], ["", "港口 厦门港 暂不可选"]))
        XCTAssertTrue(took("厦门港 CNXMN", ["", "港口"], ["", "港口"], ["", "港口", "厦门港"]))
        XCTAssertTrue(took("乙", ["", "甲"], ["", "甲"], ["", "甲", "乙"]))
    }

    func testShorterSearchWords() {
        let shorts = BrowserAgentTree.shorter
        XCTAssertEqual(shorts("Shanghai (Shanghai), China CY"), ["Shanghai", "Shanghai (Shanghai)"])
        XCTAssertEqual(shorts("宁波（北仑），中国"), ["宁波", "宁波（北仑）"])
        XCTAssertEqual(shorts("Busan, Korea CY"), ["Busan"])
        XCTAssertEqual(shorts("Rotterdam Maasvlakte II"), ["Rotterdam"])
        XCTAssertEqual(shorts("Shanghai"), [], "没有更短的写法就不换")
        XCTAssertEqual(shorts("A (B), C"), ["A (B)"], "一个字的词不用")
    }

    func testMatchRefusesToGuess() {
        XCTAssertEqual(BrowserAgentTree.match("carton", in: ["CARTON", "CARTON BOX"]), 0)
        XCTAssertEqual(BrowserAgentTree.match("PAL", in: ["CARTON", "PALLET (PL)"]), 1)
        XCTAssertNil(BrowserAgentTree.match("CA", in: ["CARTON", "CASE"]))
        XCTAssertNil(BrowserAgentTree.match("木箱", in: ["CARTON"]))
    }
}
#endif
