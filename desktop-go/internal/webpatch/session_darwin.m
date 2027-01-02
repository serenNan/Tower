// 会话浮窗：把一个会话放进小窗，浮在别的软件上面，边干别的边看、边回。关了就放掉，不占内存。
#import <Cocoa/Cocoa.h>
#import <objc/runtime.h>
#include "_cgo_export.h"
#include "webpatch_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

// 外链、下载、麦克风和主窗口一个规矩；只有打不开时不同：这里没有启动页可回，过几秒再试
@interface TowerSession : TowerWebPatch <NSWindowDelegate>
@property NSPanel *panel;
@property WKWebView *page;
@property NSURL *want;
@end

static TowerSession *session;

@interface TowerSessionPanel : NSPanel
@end

@implementation TowerSessionPanel
- (void)setFrame:(NSRect)frame display:(BOOL)flag { [super setFrame:towerQuiet ? towerTestInside(frame) : frame display:flag]; }
- (void)makeKeyAndOrderFront:(id)sender {
    if (!towerQuiet) return [super makeKeyAndOrderFront:sender];
    [self setFrame:self.frame display:YES];
    [self orderFrontRegardless];
}
@end

@implementation TowerSession

- (void)build {
    WKWebViewConfiguration *setup = [WKWebViewConfiguration new];
    setup.applicationNameForUserAgent = @"TowerLite/0.1";
    if (towerQuiet) [setup.preferences setValue:@YES forKey:@"mockCaptureDevicesEnabled"];
    [setup.userContentController addUserScript:towerBallOutScript()];
    // 网页认这个记号：收起左栏和导航，单独记住读到哪
    [setup.userContentController addUserScript:[[WKUserScript alloc] initWithSource:@"document.documentElement.classList.add('mac-session-float')"
        injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
    NSRect room = NSMakeRect(0, 0, 460, 620);
    self.page = [[TowerFloatPage alloc] initWithFrame:room configuration:setup];
    towerPageServe(self.page, NO);
    self.page.allowsBackForwardNavigationGestures = YES;
    self.page.navigationDelegate = self;
    self.page.UIDelegate = self;
    [towerPages() addObject:self.page];
    self.panel = [[TowerSessionPanel alloc] initWithContentRect:towerQuiet ? towerTestInside(room) : room
                                                      styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable | NSWindowStyleMaskUtilityWindow
                                                        backing:NSBackingStoreBuffered defer:YES];
    self.panel.title = @"会话";
    self.panel.minSize = NSMakeSize(340, 300);
    self.panel.level = NSFloatingWindowLevel;
    self.panel.hidesOnDeactivate = NO;
    self.panel.canHide = NO;
    self.panel.releasedWhenClosed = NO;
    self.panel.collectionBehavior = NSWindowCollectionBehaviorMoveToActiveSpace | NSWindowCollectionBehaviorFullScreenAuxiliary;
    self.panel.contentView = self.page;
    self.panel.delegate = self;
    [self.page addObserver:self forKeyPath:@"title" options:0 context:NULL];
    [self addPicker];
    if (towerQuiet) return towerTestGuard(self.panel);
    [self.panel center];
    [self.panel setFrameUsingName:@"TowerLiteSession"];  // 记得上次的大小和位置
    self.panel.frameAutosaveName = @"TowerLiteSession";
}

- (void)windowWillClose:(NSNotification *)note {
    self.want = nil;
    [self.page removeObserver:self forKeyPath:@"title"];
    [self.page stopLoading];
    self.page.navigationDelegate = nil;
    self.panel.delegate = nil;
    session = nil;
}

- (void)observeValueForKeyPath:(NSString *)path ofObject:(id)object change:(NSDictionary *)change context:(void *)context {
    if (self.page.title.length) self.panel.title = self.page.title;
}

// 标题栏右边的按钮：点开是左栏里那几个会话，换过去走网页自己的快速切换
- (void)addPicker {
    NSButton *button = [NSButton buttonWithImage:[NSImage imageWithSystemSymbolName:@"line.3.horizontal.circle" accessibilityDescription:@"切换会话"]
                                          target:self action:@selector(listSessions:)];
    button.bordered = NO;
    button.toolTip = @"切换会话";
    button.frame = NSMakeRect(0, 0, 28, 22);
    NSTitlebarAccessoryViewController *corner = [NSTitlebarAccessoryViewController new];
    corner.view = button;
    corner.layoutAttribute = NSLayoutAttributeRight;
    [self.panel addTitlebarAccessoryViewController:corner];
}

- (void)listSessions:(NSButton *)button {
    NSString *read = @"Array.from(document.querySelectorAll('#sidelist a[data-pid]'),a=>[a.dataset.pid,a.querySelector('.nm')?.textContent||a.dataset.pid,a.dataset.pid===document.querySelector('#main')?.dataset.pid])";
    [self.page evaluateJavaScript:read completionHandler:^(NSArray *rows, NSError *error) {
        NSMenu *menu = [NSMenu new];
        for (NSArray *row in [rows isKindOfClass:NSArray.class] ? rows : @[]) {
            NSMenuItem *one = [menu addItemWithTitle:row[1] action:@selector(goSession:) keyEquivalent:@""];
            one.target = self;
            one.representedObject = row[0];
            one.state = [row[2] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
        }
        if (!menu.numberOfItems) [menu addItemWithTitle:@"还没读到会话列表" action:nil keyEquivalent:@""];
        if (!towerQuiet) return (void)[menu popUpMenuPositioningItem:nil atLocation:NSMakePoint(0, NSMaxY(button.bounds) + 4) inView:button];
        NSLog(@"Tower 浮窗能换的会话: %@", [[menu.itemArray valueForKey:@"title"] componentsJoinedByString:@"、"]);  // 弹菜单会卡住测试，直接点最后一个
        [self goSession:menu.itemArray.lastObject];
    }];
}

- (void)goSession:(NSMenuItem *)row {
    NSString *pane = row.representedObject;
    if (!pane) return;
    [self.page callAsyncJavaScript:@"Array.from(document.querySelectorAll('#sidelist a[data-pid]')).find(a=>a.dataset.pid===pane)?.click()"
                         arguments:@{@"pane": pane} inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
}

- (void)webView:(WKWebView *)page didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (![error.domain isEqualToString:NSURLErrorDomain] || error.code == NSURLErrorCancelled) return;
    NSURL *want = self.want;
    self.panel.title = @"连不上，正在重试…";
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (want && self.want == want) [self.page loadRequest:[NSURLRequest requestWithURL:want]];
    });
}

- (void)webViewWebContentProcessDidTerminate:(WKWebView *)page {
    self.panel.title = @"页面已停，关掉重开即可";
}
@end

char *towerPagePath(void) {
    __block char *path;
    void (^look)(void) = ^{
        NSURL *url = towerMainPage().URL;
        path = strdup((towerOwnURL(url) ? [NSURLComponents componentsWithURL:url resolvingAgainstBaseURL:NO].percentEncodedPath : @"").UTF8String);
    };
    if (NSThread.isMainThread) look();
    else dispatch_sync(dispatch_get_main_queue(), look);
    return path;
}

void towerShowSession(const char *url) {
    NSURL *want = [NSURL URLWithString:@(url)];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (!session) {
            session = [TowerSession new];
            [session build];
        }
        if (![session.page.URL isEqual:want]) {
            session.want = want;
            [session.page loadRequest:[NSURLRequest requestWithURL:want]];
        }
        if (towerLocked()) return;  // 解锁后会露出来
        [session.panel makeKeyAndOrderFront:nil];
        if (towerQuiet) NSLog(@"Tower 会话浮窗开着: %d", session.panel.visible);
    });
}

void towerSessionHide(BOOL hide) {
    if (hide) [session.panel orderOut:nil];
    else if (session && !session.panel.visible) [session.panel orderFront:nil];
}

// 自动测试点一下那个按钮
void towerTestSessions(void) { [session listSessions:nil]; }

void towerCloseSession(void) {
    dispatch_async(dispatch_get_main_queue(), ^{ [session.panel close]; });
}
