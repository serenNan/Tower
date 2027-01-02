struct BrowserBookmarkLayout: Equatable {
    let visibleCount: Int
    let hiddenIndices: [Int]

    static func calculate(widths: [Double], available: Double, overflowWidth: Double,
                          spacing: Double = 6) -> BrowserBookmarkLayout {
        func result(_ visible: Int) -> BrowserBookmarkLayout {
            BrowserBookmarkLayout(visibleCount: visible, hiddenIndices: Array(visible..<widths.count))
        }
        guard !widths.isEmpty else { return result(0) }
        guard available.isFinite, available >= 0 else { return result(0) }
        let gap = spacing.isFinite ? max(0, spacing) : 0
        let sizes = widths.map { $0.isFinite && $0 >= 0 ? $0 : Double.infinity }
        let total = sizes.reduce(0, +) + Double(sizes.count - 1) * gap
        if total <= available { return result(widths.count) }
        guard overflowWidth.isFinite, overflowWidth >= 0 else { return result(0) }
        var used = 0.0
        var count = 0
        for size in sizes {
            let next = used + (count > 0 ? gap : 0) + size
            guard next + gap + overflowWidth <= available else { break }
            used = next
            count += 1
        }
        return result(count)
    }
}
