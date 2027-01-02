#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#import <UserNotifications/UserNotifications.h>
#import <objc/runtime.h>
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "kernel_darwin.h"
#import "browser_darwin.h"

// Info.plist 要求 macOS 13 起，而 Wails 固定按 10.13 编译，这类「新系统才有」的提示不适用
#pragma clang diagnostic ignored "-Wunguarded-availability-new"

// 与 core.NavAction 一一对应
enum { NavBlock = 0, NavAllow = 1, NavExternal = 2 };

static int decide(NSURL *url, BOOL mainFrame, BOOL newWindow) {
    return towerDecide((char *)(url.absoluteString ?: @"").UTF8String, mainFrame, newWindow);
}

BOOL towerQuiet = NO;

static void openOutside(NSURL *url) {
    if (towerQuiet) NSLog(@"Tower 交给系统浏览器: %@", url);
    else [NSWorkspace.sharedWorkspace openURL:url];
}

static void openShellPage(WKWebView *webView) {
    [webView loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:@"wails://wails/"]]];
}

static NSString *titlebarJS;

static void showFullScreen(WKWebView *webView) {
    BOOL full = (webView.window.styleMask & NSWindowStyleMaskFullScreen) != 0;
    [webView evaluateJavaScript:[NSString stringWithFormat:@"document.documentElement.classList.toggle('mac-fullscreen',%@)", full ? @"true" : @"false"] completionHandler:nil];
}

// 主窗口正看着哪一页，右侧浏览器跟着换
static void towerTellVisit(WKWebView *page) {
    NSURL *url = page.URL;
    towerMainMoved((char *)(towerOwnURL(url) ? url.path : @"").UTF8String);
}

// 网页说「画好了」「双击了顶部」。拖窗口用 Wails 自带的那条。
@interface TowerTitlebar : NSObject <WKScriptMessageHandler>
@end

@implementation TowerTitlebar
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    if (!message.frameInfo.isMainFrame) return;
    if ([message.name isEqualToString:@"towerBrowser"]) {
        if (!towerOwnPage(message.frameInfo.securityOrigin) || ![NSJSONSerialization isValidJSONObject:message.body]) return;
        NSData *raw = [NSJSONSerialization dataWithJSONObject:message.body options:0 error:nil];
        return towerBrowserSaid((char *)[[NSString alloc] initWithData:raw encoding:NSUTF8StringEncoding].UTF8String);
    }
    NSWindow *window = message.webView.window;
    if ([message.body isKindOfClass:NSString.class] && [message.body hasPrefix:@"theme:#"]) towerPanelTheme([message.body substringFromIndex:7]);
    if ([message.body isKindOfClass:NSString.class] && [message.body hasPrefix:@"keys:"]) towerPanelKeys([message.body substringFromIndex:5]);
    if ([message.body isEqual:@"ready"]) showFullScreen(message.webView);
    if (![message.body isEqual:@"zoom"] || (window.styleMask & NSWindowStyleMaskFullScreen)) return;
    NSString *want = [NSUserDefaults.standardUserDefaults stringForKey:@"AppleActionOnDoubleClick"];
    if ([want isEqualToString:@"Minimize"]) [window miniaturize:nil];
    else if (![want isEqualToString:@"None"]) [window zoom:nil];
}
// 换页了：要看是不是进出语音页，页面里那颗小球也要重新藏
- (void)observeValueForKeyPath:(NSString *)path ofObject:(id)page change:(NSDictionary *)change context:(void *)context {
    towerBallRefresh();
    towerTellVisit(page);
}
@end

static __weak WKWebView *mainPage;
WKWebView *towerMainPage(void) { return mainPage; }

NSHashTable<WKWebView *> *towerPages(void) {
    static NSHashTable *pages;
    if (!pages) pages = [NSHashTable weakObjectsHashTable];
    return pages;
}

// 第一次打开页面之前装上，只装主窗口，只装一次
static void addTitlebar(WKWebView *webView) {
    if (mainPage || [webView.window isKindOfClass:NSPanel.class]) return;
    mainPage = webView;
    [towerPages() addObject:webView];
    TowerTitlebar *bar = [TowerTitlebar new];
    objc_setAssociatedObject(webView, "towerTitlebar", bar, OBJC_ASSOCIATION_RETAIN);
    WKUserContentController *user = webView.configuration.userContentController;
    [user addScriptMessageHandler:bar name:@"towerWindow"];
    [user addScriptMessageHandler:bar name:@"towerBrowser"];
    towerPageServe(webView, YES);
    webView.allowsBackForwardNavigationGestures = YES;  // 触控板两指左右滑，前进后退
    [user addUserScript:[[WKUserScript alloc] initWithSource:titlebarJS injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
    [user addUserScript:towerBallOutScript()];
    [webView addObserver:bar forKeyPath:@"URL" options:0 context:NULL];
    for (NSNotificationName name in @[NSWindowDidEnterFullScreenNotification, NSWindowDidExitFullScreenNotification])
        [NSNotificationCenter.defaultCenter addObserverForName:name object:nil queue:nil usingBlock:^(NSNotification *note) { showFullScreen(webView); }];
    if (towerQuiet) towerTestWebView(webView);
    if (towerLocked()) towerLockRefresh();
}

BOOL towerOwnURL(NSURL *url) { return [@[@"http", @"https"] containsObject:url.scheme ?: @""] && decide(url, YES, NO) == NavAllow; }

BOOL towerOwnPage(WKSecurityOrigin *origin) {
    NSURLComponents *from = [NSURLComponents new];
    from.scheme = origin.protocol;
    from.host = origin.host;
    if (origin.port) from.port = @(origin.port);
    return towerOwnURL(from.URL);
}

// 点了以前的通知才打开程序时，系统只在启动完成前找人接；Wails 接手晚，先由它顶着
@interface TowerNoticeClick : NSObject <UNUserNotificationCenterDelegate>
@end

@implementation TowerNoticeClick
// 没开会话通知时也是它顶着：窗口在最前，到点提醒照样要露出来
- (void)userNotificationCenter:(UNUserNotificationCenter *)center willPresentNotification:(UNNotification *)notice withCompletionHandler:(void (^)(UNNotificationPresentationOptions))done {
    done(UNNotificationPresentationOptionBanner | UNNotificationPresentationOptionList | UNNotificationPresentationOptionSound);
}
- (void)userNotificationCenter:(UNUserNotificationCenter *)center didReceiveNotificationResponse:(UNNotificationResponse *)response withCompletionHandler:(void (^)(void))done {
    NSString *path = response.notification.request.content.userInfo[@"path"];
    if ([path isKindOfClass:NSString.class]) towerNoticeClick((char *)path.UTF8String);
    done();
}
@end

static void readyForNotices(void) {
    static TowerNoticeClick *click;
    static id<NSObject> awake;
    // 窗口藏着时系统会给程序降频，提醒就晚了
    awake = [NSProcessInfo.processInfo beginActivityWithOptions:NSActivityUserInitiatedAllowingIdleSystemSleep reason:@"等新通知"];
    [NSNotificationCenter.defaultCenter addObserverForName:NSApplicationWillFinishLaunchingNotification object:nil queue:nil usingBlock:^(NSNotification *note) {
        if (towerQuiet) return towerTestColdClick();
        if (!NSBundle.mainBundle.bundleIdentifier) return;
        click = [TowerNoticeClick new];
        UNUserNotificationCenter.currentNotificationCenter.delegate = click;
    }];
}

@implementation TowerWebPatch

- (WKWebView *)webView:(WKWebView *)webView
    createWebViewWithConfiguration:(WKWebViewConfiguration *)configuration
               forNavigationAction:(WKNavigationAction *)action
                    windowFeatures:(WKWindowFeatures *)features {
    if (decide(action.request.URL, YES, YES) == NavExternal) openOutside(action.request.URL);
    return nil;
}

- (void)webView:(WKWebView *)webView
    decidePolicyForNavigationAction:(WKNavigationAction *)action
                    decisionHandler:(void (^)(WKNavigationActionPolicy))done {
    addTitlebar(webView);
    if (!action.targetFrame) {  // 要开新窗口的，留给上面那个方法判断
        done(action.shouldPerformDownload ? WKNavigationActionPolicyDownload : WKNavigationActionPolicyAllow);
        return;
    }
    int where = decide(action.request.URL, action.targetFrame.isMainFrame, NO);
    if (where == NavExternal) openOutside(action.request.URL);
    if (where != NavAllow) done(WKNavigationActionPolicyCancel);
    else if (webView == mainPage && action.targetFrame.isMainFrame && !action.shouldPerformDownload)
        towerFlightTurn(action.request.URL, ^{ towerPageTurn(webView, action, done); });
    else done(action.shouldPerformDownload ? WKNavigationActionPolicyDownload : WKNavigationActionPolicyAllow);
}

- (void)webView:(WKWebView *)webView
    decidePolicyForNavigationResponse:(WKNavigationResponse *)response
                      decisionHandler:(void (^)(WKNavigationResponsePolicy))done {
    NSString *how = nil;
    if ([response.response isKindOfClass:NSHTTPURLResponse.class])
        how = [(NSHTTPURLResponse *)response.response valueForHTTPHeaderField:@"Content-Disposition"];
    BOOL attachment = [how.lowercaseString hasPrefix:@"attachment"];
    done(attachment || !response.canShowMIMEType ? WKNavigationResponsePolicyDownload : WKNavigationResponsePolicyAllow);
}

- (void)webView:(WKWebView *)webView navigationAction:(WKNavigationAction *)action didBecomeDownload:(WKDownload *)download {
    download.delegate = (id<WKDownloadDelegate>)self;
}

- (void)webView:(WKWebView *)webView navigationResponse:(WKNavigationResponse *)response didBecomeDownload:(WKDownload *)download {
    download.delegate = (id<WKDownloadDelegate>)self;
}

- (void)download:(WKDownload *)download
    decideDestinationUsingResponse:(NSURLResponse *)response
                 suggestedFilename:(NSString *)name
                 completionHandler:(void (^)(NSURL *))done {
    char *path = towerDownloadPath((char *)name.UTF8String);
    NSURL *file = [NSURL fileURLWithPath:@(path)];
    free(path);
    // 记在下载对象上，完成时让程序坞里的「下载」跳一下
    objc_setAssociatedObject(download, "towerFile", file.path, OBJC_ASSOCIATION_COPY);
    done(file);
}

- (void)downloadDidFinish:(WKDownload *)download {
    NSString *path = objc_getAssociatedObject(download, "towerFile");
    [NSDistributedNotificationCenter.defaultCenter postNotificationName:@"com.apple.DownloadFileFinished" object:path];
}

- (void)download:(WKDownload *)download didFailWithError:(NSError *)error resumeData:(NSData *)data {
    NSLog(@"Tower 下载失败: %@ %ld", error.domain, (long)error.code);
    NSBeep();
}

- (void)webView:(WKWebView *)webView didStartProvisionalNavigation:(WKNavigation *)navigation {
    if (webView == mainPage) towerPageStarted();
}

// 地址一开始加载就变，那时换上来的还是旧页面；真换上来了再把里面那颗小球藏一次
- (void)webView:(WKWebView *)webView didCommitNavigation:(WKNavigation *)navigation {
    if (webView != mainPage) return towerBallRefresh();
    towerFlightArrived();
    towerPanelTellPage();
}

- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    // 只管「连不上」；用户取消、转成下载都不算失败
    if (![error.domain isEqualToString:NSURLErrorDomain] || error.code == NSURLErrorCancelled) return;
    NSURL *failed = error.userInfo[NSURLErrorFailingURLErrorKey];
    towerLoadFailed((char *)(failed.absoluteString ?: @"").UTF8String, (char *)(error.localizedDescription ?: @"").UTF8String);
    openShellPage(webView);
}

// 麦克风只给 Tower 自己的页面，不必每次再问；系统那道询问照常。摄像头没有页面要用，不给。
- (void)webView:(WKWebView *)webView
    requestMediaCapturePermissionForOrigin:(WKSecurityOrigin *)origin
                          initiatedByFrame:(WKFrameInfo *)frame
                                      type:(WKMediaCaptureType)type
                           decisionHandler:(void (^)(WKPermissionDecision))done {
    // 页面和真正来要的那个内嵌框都得是 Tower 的，不让别家的内嵌页借光
    BOOL allow = type == WKMediaCaptureTypeMicrophone && towerOwnPage(origin) && towerOwnPage(frame.securityOrigin);
    if (!allow) NSLog(@"Tower 没给麦克风或摄像头: %@", frame.securityOrigin.host);
    done(allow ? WKPermissionDecisionGrant : WKPermissionDecisionDeny);
}

- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
    if (towerCrashed()) [webView reload];
    else openShellPage(webView);
}

@end

const char *towerInstall(const char *titlebar) {
    titlebarJS = @(titlebar);
    towerKernelPrepare();
    readyForNotices();
    towerWatchScreens();
    towerMenuInChinese();
    towerLockWatch();
    Class target = NSClassFromString(@"WailsContext");
    if (!target) return "找不到 WailsContext，Wails 版本可能变了";
    unsigned count = 0;
    Method *methods = class_copyMethodList(TowerWebPatch.class, &count);
    const char *problem = NULL;
    for (unsigned i = 0; i < count; i++) {
        SEL name = method_getName(methods[i]);
        // 已经有同名方法说明新版 Wails 自己做了，别悄悄盖掉
        if (!class_addMethod(target, name, method_getImplementation(methods[i]), method_getTypeEncoding(methods[i])))
            problem = "Wails 新版已自带同名处理，需要重新核对补丁";
    }
    free(methods);
    return problem ?: towerPageInstall();
}

bool towerFocused(void) {
    __block bool yes;
    void (^look)(void) = ^{ yes = NSApp.active && NSApp.keyWindow != nil; };
    if (NSThread.isMainThread) look();
    else dispatch_sync(dispatch_get_main_queue(), look);
    return yes;
}
