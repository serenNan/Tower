/// 灵动岛的光球该胀多大、什么时候值得更新一次。每 0.1 秒听一段；岛由系统代画，更新得太密会被拦，所以攒着次数用。
struct VoicePace {
    /// 平均多久能换一次大小，单位是段：5 段就是半秒。
    static let gap = 5.0
    /// 小声时也要看得见在动。
    static let low = 0.48
    /// 眼下该多大，0–100；静够 0.3 秒就是 0，字和字之间的空当不算。
    private(set) var want = 0
    private var usual = -32.0, heard = 0.0                  // 用户平时说话多响（分贝）：开头几句跟得快，之后慢慢跟
    private var recent: [Double] = []
    private var spare = 2.0

    /// learns：是用户在说话，才拿来估平时多响；旁人说话、念回答的回声不算。
    mutating func hear(_ loud: Double, _ decibels: Double, learns: Bool) {
        spare = min(2, spare + 1 / Self.gap)
        var level = 0.0
        if loud > 0.08 {
            level = max(0.06, min(1, 0.66 + (decibels - usual) * 0.038))
            if learns {
                heard += 1
                usual = max(-55, min(-15, usual + (decibels - usual) * max(0.005, 1 / (20 + heard))))
            }
        }
        recent = (recent + [level]).suffix(3)
        let top = recent.max() ?? 0
        want = top == 0 ? 0 : Int((max(Self.low, top) * 100).rounded())
    }

    /// 岛上现在是 now，要不要换、换成多少。总留着一次，开口和停下就不用等。
    mutating func next(after now: Int) -> Int? {
        let turns = (want == 0) != (now == 0)
        guard spare >= 1, turns || abs(want - now) > 7 && spare > 1.95 else { return nil }
        spare -= 1
        return want
    }
}
