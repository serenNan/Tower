import AppKit
import WebKit

extension MacWebController {
    func showBrowserFind() {
        if browserFindBar.superview == nil {
            browserFindBar.translatesAutoresizingMaskIntoConstraints = false
            browser.view.addSubview(browserFindBar)
            NSLayoutConstraint.activate([
                browserFindBar.trailingAnchor.constraint(equalTo: browser.view.trailingAnchor, constant: -8),
                browserFindBar.topAnchor.constraint(equalTo: browser.controls.bottomAnchor, constant: 4),
                browserFindBar.widthAnchor.constraint(equalToConstant: 240),
                browserFindBar.widthAnchor.constraint(lessThanOrEqualTo: browser.view.widthAnchor, constant: -16),
            ])
            browserFindBar.next = { [weak self] in self?.findInBrowser(backwards: false) }
            browserFindBar.previous = { [weak self] in self?.findInBrowser(backwards: true) }
            browserFindBar.onClose = { [weak self] in
                guard let self else { return }
                self.browserFindBar.isHidden = true
                self.focusActiveBrowserTab()
            }
        }
        browserFindBar.isHidden = false
        browser.view.layoutSubtreeIfNeeded()
        view.window?.makeFirstResponder(browserFindBar.field)
        browserFindBar.field.selectText(nil)
    }

    func findInBrowser(backwards: Bool) {
        let query = browserFindBar.field.stringValue
        guard !query.isEmpty else { return }
        // 走适配层：Chromium 没有 WKWebView.find。
        let page = browser.page
        Task { @MainActor [weak self] in
            let found = await page.find(query, backwards: backwards)
            guard let self, self.browser.page === page,
                  self.browserFindBar.field.stringValue == query else { return }
            self.browserFindBar.showResult(found: found)
        }
    }
}
