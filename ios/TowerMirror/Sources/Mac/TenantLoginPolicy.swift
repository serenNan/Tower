import Foundation

enum TenantLoginPolicy {
    static func matches(_ url: URL, loginURL: URL) -> Bool {
        guard ["http", "https"].contains(url.scheme?.lowercased() ?? ""),
              url.scheme?.lowercased() == loginURL.scheme?.lowercased(),
              url.host?.lowercased() == loginURL.host?.lowercased(),
              url.user == nil, url.password == nil, loginURL.user == nil, loginURL.password == nil else { return false }
        return url.port == 8090 && loginURL.port == 8090
    }

    static func isLoginPage(_ url: URL, hasForm: Bool) -> Bool {
        url.path.trimmingCharacters(in: CharacterSet(charactersIn: "/")) == "login" || hasForm
    }

    static func failure(url: URL, hasForm: Bool, error: String) -> String? {
        let message = error.trimmingCharacters(in: .whitespacesAndNewlines)
        if !message.isEmpty { return String(message.prefix(180)) }
        return isLoginPage(url, hasForm: hasForm) ? "仍在登录页" : nil
    }
}

enum TenantLoginScripts {
    static let fields = """
    const organization = document.querySelector('input[autocomplete=organization]');
    const username = document.querySelector('input[autocomplete=username]');
    const password = document.querySelector('input[autocomplete=current-password]');
    const submit = document.querySelector('button[type=submit]');
    """

    static let probe = fields + """
    const errors = [...document.querySelectorAll('[role=alert],.ant-alert-error-message,.ant-form-item-explain-error,.error-message,[data-login-error],.auth form .err')]
      .filter(el => !el.matches('input,textarea,select') && el.getClientRects().length > 0).map(el => el.textContent.trim()).filter(Boolean);
    return {hasForm: !!(organization && username && password && submit), error: errors.join('，'), href: location.href};
    """

    static let submit = fields + """
    if (document.visibilityState !== 'visible' || location.href !== expectedURL || location.origin !== expectedOrigin ||
        !organization || !username || !password || !submit || submit.disabled) return false;
    const setValue = (el, value) => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,value);
      el.dispatchEvent(new Event('input',{bubbles:true}));
    };
    setValue(organization, companyField);
    setValue(username, account);
    setValue(password, secret);
    submit.click();
    return true;
    """
}
