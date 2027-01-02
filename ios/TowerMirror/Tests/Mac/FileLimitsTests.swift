#if os(macOS)
import XCTest
@testable import TowerMac

final class FileLimitsTests: XCTestCase {
    func testReadsEveryWayALimitIsWritten() {
        XCTAssertEqual(FileLimits.rules([".PDF", ".pdf", "image/*"]), [".pdf", "image/*"])
        XCTAssertEqual(FileLimits.rules(["*.pdf;*.doc", "图片|.png; .jpg"]), [".pdf", ".doc", ".png", ".jpg"])
    }

    func testNoLimitWhenAnythingGoesOrTheTypeIsUnknown() {
        for open in [[], [""], ["*/*"], [".pdf", "*"], [".pdf", "application/x-tower-unheard-of"]] {
            XCTAssertEqual(FileLimits.rules(open), [], "\(open)")
        }
    }

    func testFits() {
        let sheet = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        for (file, rule, fits) in [("/a/提单.PDF", ".pdf", true), ("/a/提单.pdf", "application/pdf", true), ("/a/唛头.png", "image/*", true),
                                   ("/a/提单.pdf", "image/*", false), ("/a/箱单.xlsx", sheet, true), ("/a/箱单.xls", sheet, false),
                                   ("/a/无后缀", "image/*", false), ("/a/包.tar.gz", ".tar.gz", true), ("/a/pdf", ".pdf", false)] {
            XCTAssertEqual(FileLimits.fits(file, rule), fits, "\(file) \(rule)")
        }
    }
}
#endif
