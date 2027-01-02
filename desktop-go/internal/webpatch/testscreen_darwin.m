// 自动测试专用：只在虚拟屏上开窗，不抢焦点，不碰真的麦克风、鼠标和菜单栏。平时一行都不跑。
#import <Cocoa/Cocoa.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browserpanel_darwin.h"
#import "ball_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

void towerTokenCookie(const char *host, const char *token);
void towerTokenForget(void);
void towerTestSessions(void);
void towerTestLock(double seconds);
void towerWebMouse(int number, int ticket, double x, double y, bool press);
static CGDirectDisplayID testDisplay;

static void ignoreActivate(id self, SEL _cmd, BOOL flag) {}

// 假装用户从访达拖了个文件进来：真拖要占用用户的鼠标
@interface TowerFakeDrag : NSObject
@property(strong) NSPasteboard *draggingPasteboard;
@property(weak) NSWindow *draggingDestinationWindow;
@property NSPoint draggingLocation;
@property NSInteger numberOfValidItemsForDrop;
@property BOOL animatesToDestination;
@property NSDraggingFormation draggingFormation;
@end

@implementation TowerFakeDrag
- (NSDragOperation)draggingSourceOperationMask { return NSDragOperationCopy; }
- (NSPoint)draggedImageLocation { return self.draggingLocation; }
- (NSImage *)draggedImage { return nil; }
- (id)draggingSource { return nil; }
- (NSInteger)draggingSequenceNumber { return 1; }
- (void)enumerateDraggingItemsWithOptions:(NSUInteger)o forView:(NSView *)v classes:(NSArray *)c searchOptions:(NSDictionary *)s usingBlock:(id)b {}
@end

// 假装鼠标停在小球边上、球底下有个按钮，一秒后走开
static void testDodge(void) {
    NSPoint at = towerBall.center;
    __block int n = 0;
    [NSTimer scheduledTimerWithTimeInterval:.08 repeats:YES block:^(NSTimer *timer) {
        BOOL gone = ++n > 12;
        towerDodgeStep((TowerDodgeSeen){.x = at.x + (gone ? 600 : 28), .y = at.y, .trusted = true, .control = {at.x - 30, at.y - 12, gone ? 0 : 60, 24}});
        if (n > 40) [timer invalidate];
    }];
}

// 假装鼠标停在小窗角上、球上，看系统把那一点的点击算给谁
static void testTouch(void) {
    NSRect r = towerBall.panel.frame;
    NSPoint corner = NSMakePoint(NSMinX(r) + 3, NSMinY(r) + 3), mid = towerBall.center;
    BOOL (^mine)(NSPoint) = ^BOOL(NSPoint at) {
        towerBallTouch(at);
        [CATransaction flush];
        [NSThread sleepForTimeInterval:.1];
        return [NSWindow windowNumberAtPoint:at belowWindowWithWindowNumber:0] == towerBall.panel.windowNumber;
    };
    BOOL before = [NSWindow windowNumberAtPoint:corner belowWindowWithWindowNumber:0] == towerBall.panel.windowNumber;
    BOOL edge = mine(corner), on = mine(mid), again = mine(corner), away = mine(NSMakePoint(NSMinX(r) - 200, NSMinY(r)));
    NSLog(@"Tower 点小球窗口 原先角上: %d 角上: %d 球上: %d 再到角上: %d 走远: %d 还穿着: %d", before, edge, on, again, away, towerBall.panel.ignoresMouseEvents);
}

// 给网页一张假小票，再收回，看还剩没剩
static void testToken(void) {
    void (^count)(NSString *) = ^(NSString *when) {
        dispatch_semaphore_t end = dispatch_semaphore_create(0);
        dispatch_async(dispatch_get_main_queue(), ^{
            [WKWebsiteDataStore.defaultDataStore.httpCookieStore getAllCookies:^(NSArray<NSHTTPCookie *> *all) {
                NSLog(@"Tower 小票%@: %lu", when, (unsigned long)[[all valueForKey:@"name"] filteredArrayUsingPredicate:[NSPredicate predicateWithFormat:@"SELF == 'tower_t'"]].count);
                dispatch_semaphore_signal(end);
            }];
        });
        dispatch_semaphore_wait(end, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC));
    };
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
        towerTokenCookie("tower.test", "demo-token");
        count(@"给了");
        towerTokenForget();
        count(@"收回后");
    });
}

@interface TowerTestPage : NSObject <WKScriptMessageHandler>
@end

@implementation TowerTestPage
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    WKWebView *view = message.webView;
    if ([message.name isEqual:@"towerTestPick"]) return towerTrayPick((char *)[message.body UTF8String]);
    if ([message.name isEqual:@"towerTestPanel"]) {  // 假装在网页面板上点了什么、按了快捷键
        NSString *op = message.body[0], *said = message.body[1];
        if ([op isEqual:@"key"]) towerPanelAct(said);
        else if ([op isEqual:@"menu"]) {  // 假装点了顶部菜单里的一项
            for (NSMenuItem *top in NSApp.mainMenu.itemArray) {
                NSInteger at = [top.submenu indexOfItemWithTitle:said];
                if (at >= 0) [top.submenu performActionForItemAtIndex:at];
            }
        }
        else if ([op isEqual:@"lock"]) towerTestLock(said.doubleValue);
        else if ([op isEqual:@"run"]) [view evaluateJavaScript:said completionHandler:nil];  // 当作用户自己点的
        else if ([op isEqual:@"sessions"]) towerTestSessions();
        else if ([op isEqual:@"music"]) towerTestMusic();
        else if ([op isEqual:@"dodge"]) testDodge();
        else if ([op isEqual:@"touch"]) testTouch();
        else if ([op isEqual:@"token"]) testToken();
        else if ([op isEqual:@"tap"]) towerWebMouse([towerSide.now[@"current"] intValue], 0, 10, 10, YES);  // 用户自己点网页左上角
        else if ([op isEqual:@"risk"]) [towerSide.risk performClick:nil];
        else if ([op isEqual:@"find"]) {
            towerSide.find.field.stringValue = said;
            [towerSide.find open];
        } else towerPick(op.UTF8String, 0, said);
        return;
    }
    if ([message.name isEqual:@"towerTestDrag"]) {  // 真拖要占用用户的鼠标，只走松手后的那一段
        towerBallDropped([message.body[0] doubleValue], [message.body[1] doubleValue]);
        return;
    }
    NSString *file = NSProcessInfo.processInfo.environment[@"TOWER_LITE_TEST_DROP"];
    if (!file) return;
    TowerFakeDrag *drag = [TowerFakeDrag new];
    drag.draggingPasteboard = [NSPasteboard pasteboardWithUniqueName];
    [drag.draggingPasteboard writeObjects:@[[NSURL fileURLWithPath:file]]];
    drag.draggingDestinationWindow = view.window;
    drag.draggingLocation = NSMakePoint(NSMidX(view.bounds), NSMidY(view.bounds));
    id<NSDraggingInfo> info = (id<NSDraggingInfo>)drag;
    [view draggingEntered:info];
    // 网页要先答应收，才能松手
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 300 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        [view draggingUpdated:info];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 300 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            BOOL took = [view prepareForDragOperation:info] && [view performDragOperation:info];
            NSLog(@"Tower 假拖放: %@", took ? @"收了" : @"没收");
        });
    });
}
@end

void towerTestColdClick(void) {
    NSString *path = NSProcessInfo.processInfo.environment[@"TOWER_LITE_TEST_COLD"];
    if (path) towerNoticeClick((char *)path.UTF8String);
}

void towerTestPick(void) {
    NSString *pick = NSProcessInfo.processInfo.environment[@"TOWER_LITE_TEST_PICK"];
    static dispatch_once_t once;
    if (pick) dispatch_once(&once, ^{
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{
            NSWindow *window = towerMainPage().window;
            [window.delegate windowShouldClose:window];
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{
                NSMutableArray *left = [NSMutableArray new];
                for (NSWindow *one in NSApp.windows) if (one.visible && one.title.length) [left addObject:one.title];
                NSLog(@"Tower 关窗后藏着: %d，还露着的小窗: %@", NSApp.hidden, [left componentsJoinedByString:@"、"]);
                towerTrayPick((char *)pick.UTF8String);
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{
                    NSLog(@"Tower 点过之后藏着: %d，抢了焦点: %d", NSApp.hidden, NSApp.active);
                });
            });
        });
    });
}

// 设置页在程序自己的地址上，演示服务的脚本进不去：读一眼有什么，再点取消
static void lookPrefs(WKWebView *webView) {
    [NSTimer scheduledTimerWithTimeInterval:.5 repeats:YES block:^(NSTimer *timer) {
        if (![webView.URL.scheme isEqual:@"wails"]) return;
        [webView evaluateJavaScript:@"document.querySelector('.box').dataset.state==='edit'?document.getElementById('title').textContent+' '+servers.children.length+' '+servers.querySelector('input').value:''"
                  completionHandler:^(NSString *seen, NSError *error) {
            if (!seen.length) return;
            NSLog(@"Tower 设置页: %@", seen);
            if ([NSProcessInfo.processInfo.environment[@"TOWER_LITE_TEST_PREFS"] isEqual:@"1"]) [webView evaluateJavaScript:@"document.getElementById('change').click()" completionHandler:nil];
        }];
    }];
}

void towerTestWebView(WKWebView *webView) {
    if (NSProcessInfo.processInfo.environment[@"TOWER_LITE_TEST_PREFS"]) lookPrefs(webView);
    if (NSProcessInfo.processInfo.environment[@"TOWER_LITE_TEST_CLOSE"])
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
            [webView.window.delegate windowShouldClose:webView.window];
            NSLog(@"Tower 测试，关了窗: %d", NSApp.hidden);
        });
    [webView.configuration.userContentController addScriptMessageHandler:[TowerTestPage new] name:@"towerTestDrop"];
    [webView.configuration.userContentController addScriptMessageHandler:[TowerTestPage new] name:@"towerTestPick"];
    [webView.configuration.userContentController addScriptMessageHandler:[TowerTestPage new] name:@"towerTestPanel"];
    // 假麦克风：不弹系统询问，也不碰真的
    [webView.configuration.preferences setValue:@YES forKey:@"mockCaptureDevicesEnabled"];
}

void towerTestBall(WKUserContentController *user) { [user addScriptMessageHandler:[TowerTestPage new] name:@"towerTestDrag"]; }

static NSScreen *testScreen(void) {
    for (NSScreen *screen in NSScreen.screens)
        if ([screen.deviceDescription[@"NSScreenNumber"] unsignedIntValue] == testDisplay) return screen;
    NSLog(@"虚拟屏没了，退出，不把窗口放到别的屏上");
    exit(3);
}

// Wails 启动后还会居中、改大小，都会把窗口带回主屏：每次改位置都先挪进虚拟屏
static NSRect keepInside(NSRect frame) {
    NSRect room = testScreen().visibleFrame;
    if (NSContainsRect(room, frame)) return frame;
    frame.size.width = MIN(frame.size.width, room.size.width);
    frame.size.height = MIN(frame.size.height, room.size.height);
    frame.origin = room.origin;
    return frame;
}

NSArray<NSScreen *> *towerScreens(void) { return towerQuiet ? @[testScreen()] : NSScreen.screens; }

NSRect towerTestInside(NSRect frame) { return keepInside(frame); }

void towerTestGuard(NSWindow *window) {
    [NSNotificationCenter.defaultCenter addObserverForName:NSWindowDidChangeScreenNotification object:window queue:nil usingBlock:^(NSNotification *note) {
        NSWindow *moved = note.object;
        if (!moved.visible || moved.screen == testScreen()) return;  // 还没露面的小窗不算
        NSLog(@"窗口离开了虚拟屏，退出");
        exit(3);
    }];
}

@interface TowerTestWindow : NSWindow
@end

@implementation TowerTestWindow
- (void)setFrame:(NSRect)frame display:(BOOL)flag { [super setFrame:keepInside(frame) display:flag]; }
- (void)setFrame:(NSRect)frame display:(BOOL)flag animate:(BOOL)animate { [super setFrame:keepInside(frame) display:flag]; }
- (void)center { [self setFrame:self.frame display:YES]; }
- (void)performWindowDragWithEvent:(NSEvent *)event { NSLog(@"Tower 拖窗口"); }  // 真拖要跟着用户的鼠标走，测试里只记一笔
- (void)makeKeyAndOrderFront:(id)sender {
    [self center];
    towerTestGuard(self);
    [self orderFrontRegardless];
}
@end

const char *towerTestOn(unsigned int display) {
    if (!CGDisplayIsActive(display)) return "没有这块虚拟屏";
    if (CGDisplayIsMain(display)) return "这是正在用的主屏，不在上面测";
    // cua-driver 建的虚拟屏固定报这组厂商号和型号；实体屏（含外接、内置）一律不收
    if (CGDisplayVendorNumber(display) != 0x505 || CGDisplayModelNumber(display) != 0x5678) return "不是 cua-driver 建的虚拟屏，不在上面测";
    Class window = NSClassFromString(@"WailsWindow");
    if (!window || class_getSuperclass(window) != NSWindow.class) return "Wails 的窗口变了，没法保证只在虚拟屏上开";
    unsigned count = 0;
    Method *methods = class_copyMethodList(TowerTestWindow.class, &count);
    BOOL all = YES;
    for (unsigned i = 0; i < count; i++)
        all = class_addMethod(window, method_getName(methods[i]), method_getImplementation(methods[i]), method_getTypeEncoding(methods[i])) && all;
    free(methods);
    if (!all) return "Wails 的窗口变了，没法保证只在虚拟屏上开";
    testDisplay = display;
    towerQuiet = YES;
    // 兜底：系统弹框之类不走上面的窗口类，露在别的屏上就马上退出
    NSTimer *watch = [NSTimer timerWithTimeInterval:.1 repeats:YES block:^(NSTimer *timer) {
        for (NSWindow *one in NSApp.windows) {
            if (!one.visible || NSContainsRect(testScreen().frame, one.frame)) continue;
            NSLog(@"有窗口露在虚拟屏外面（%@），退出", one.className);
            exit(3);
        }
    }];
    [NSRunLoop.mainRunLoop addTimer:watch forMode:NSRunLoopCommonModes];
    method_setImplementation(class_getInstanceMethod(NSApplication.class, @selector(activateIgnoringOtherApps:)), (IMP)ignoreActivate);
    Method policy = class_getInstanceMethod(NSApplication.class, @selector(setActivationPolicy:));
    BOOL (*set)(id, SEL, NSApplicationActivationPolicy) = (void *)method_getImplementation(policy);
    method_setImplementation(policy, imp_implementationWithBlock(^BOOL(id app, NSApplicationActivationPolicy _) {
        return set(app, @selector(setActivationPolicy:), NSApplicationActivationPolicyAccessory);
    }));
    // 把藏起来的窗口叫回来时也别抢焦点
    method_setImplementation(class_getInstanceMethod(NSApplication.class, @selector(unhide:)),
                             imp_implementationWithBlock(^(NSApplication *app, id sender) { [app unhideWithoutActivation]; }));
    return NULL;
}
