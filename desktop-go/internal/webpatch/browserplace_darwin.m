// 网页面板放在哪、什么时候露出来，以及存账号那个框。
#import <QuartzCore/QuartzCore.h>
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browserpanel_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

TowerSidePanel *towerSide;
static NSColor *paper;  // 主页面的底色
static NSView *parked;
static BOOL panelOpen;  // 收起的动画还没走完时，面板看得见但已经算关了
static int slide;       // 第几次开合；动画走完时对不上，说明中途又点了一次

// 窗口外沿放一块看不见的地方：放在这儿的网页不当自己藏起来，AI 照样能用
void towerWebPark(NSView *view) {
    NSView *room = towerMainPage().superview;
    if (!parked) {
        parked = [NSView new];
        parked.autoresizingMask = NSViewMinXMargin;
    }
    if (room && parked.superview != room) {
        [room addSubview:parked];
        parked.frame = NSMakeRect(NSMaxX(room.bounds) + 10, 0, 1280, 800);
    }
    NSSize size = towerSide.page.bounds.size;
    if (size.width >= 300 && size.height >= 300) [view setFrameSize:size];
    [view setFrameOrigin:NSZeroPoint];
    view.autoresizingMask = 0;
    view.hidden = NO;
    [parked addSubview:view];
}

BOOL towerPanelIsOpen(void) { return panelOpen; }
BOOL towerWebShown(NSView *view) { return towerTheaterHolds(view) || panelOpen && view.superview == towerSide.page && view.window.visible && !NSApp.hidden; }

static NSString *openJS(BOOL on) { return [NSString stringWithFormat:@"document.documentElement.classList.toggle('mac-browser-open',%@)", on ? @"true" : @"false"]; }

// 主页面和面板各该在哪。收起时面板停在窗口右沿外面，宽度不变，滑动时里面的网页不用重排
static void places(NSRect *mainAt, NSRect *sideAt) {
    NSRect all = towerMainPage().superview.bounds;
    CGFloat width = MAX(MIN(towerSide.width, all.size.width - LeastMain), LeastPanel);
    // 窗口太窄放不下两块，就整个盖上去，收起时主页面还在；红黄绿按钮要给它让位
    BOOL cover = all.size.width < LeastPanel + LeastMain, screen = (towerMainPage().window.styleMask & NSWindowStyleMaskFullScreen) != 0, full = [towerSide.now[@"full"] boolValue];
    towerSide.top.edgeInsets = NSEdgeInsetsMake(0, (cover || full) && !screen ? 80 : 8, 0, 8);
    // 铺满时主页面还照原来的宽度待在底下，退出来不用重排
    *mainAt = NSMakeRect(0, 0, all.size.width - (panelOpen && !cover ? width : 0), all.size.height);
    if (cover || full) width = all.size.width;
    *sideAt = NSMakeRect(all.size.width - (panelOpen ? width : 0), 0, width, all.size.height);
}

void towerPanelLayout(void) {
    WKWebView *main = towerMainPage();
    if (!main.superview) return;
    NSRect mainAt, sideAt;
    places(&mainAt, &sideAt);
    main.frame = mainAt;
    towerSide.frame = sideAt;
    [parked setFrameOrigin:NSMakePoint(NSMaxX(main.superview.bounds) + 10, 0)];
}

// 收起走完才藏起来、把网页挪走，不然滑动时面板是空的
static void settle(void) {
    towerPanelLayout();
    if (panelOpen) return;
    towerSide.hidden = YES;
    for (NSView *old in towerSide.page.subviews.copy) [old removeFromSuperview];
}

// 面板滑进滑出，主页面同时让位。用户在系统里关了动态效果，或窗口没露着，就一步到位
static void slidePanel(void) {
    int mine = ++slide;
    if (NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion || !towerSide.window.visible) return settle();
    __block int steps = 0;
    id counting = nil;
    if (towerQuiet) {  // 自动测试数一数走了几步
        towerMainPage().postsFrameChangedNotifications = YES;
        counting = [NSNotificationCenter.defaultCenter addObserverForName:NSViewFrameDidChangeNotification object:towerMainPage() queue:nil usingBlock:^(NSNotification *note) { steps++; }];
    }
    [NSAnimationContext runAnimationGroup:^(NSAnimationContext *motion) {
        motion.duration = .2;
        motion.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseInEaseOut];
        NSRect mainAt, sideAt;
        places(&mainAt, &sideAt);
        towerMainPage().animator.frame = mainAt;
        towerSide.animator.frame = sideAt;
    } completionHandler:^{
        if (counting) [NSNotificationCenter.defaultCenter removeObserver:counting];
        if (mine == slide) settle();
        if (towerQuiet) NSLog(@"Tower 面板滑了 %@，主页面 %.0f", steps > 4 ? @"好几步" : [NSString stringWithFormat:@"%d 步", steps], towerMainPage().frame.size.width);
    }];
}

static NSAppearance *scheme(void) {
    if (!paper) return nil;
    BOOL dark = .3 * paper.redComponent + .6 * paper.greenComponent + .1 * paper.blueComponent < .5;
    return [NSAppearance appearanceNamed:dark ? NSAppearanceNameDarkAqua : NSAppearanceNameAqua];
}

void towerPanelTheme(NSString *hex) {
    unsigned rgb = 0;
    if (hex.length != 6 || ![[NSScanner scannerWithString:hex] scanHexInt:&rgb]) return;
    CGFloat r = (rgb >> 16) / 255., g = (rgb >> 8 & 255) / 255., b = (rgb & 255) / 255.;
    paper = [NSColor colorWithSRGBRed:r green:g blue:b alpha:1];
    towerSide.paper = paper;
    towerSide.appearance = scheme();
    towerSide.needsDisplay = YES;
}

// 会话页要知道右侧开着：侧栏收窄、顶上让位
void towerPanelTellPage(void) { [towerMainPage() evaluateJavaScript:openJS(panelOpen) completionHandler:nil]; }

void towerPanelShow(const char *json) {
    NSDictionary *now = [NSJSONSerialization JSONObjectWithData:[@(json) dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    dispatch_async(dispatch_get_main_queue(), ^{
        BOOL open = [now[@"open"] boolValue], was = panelOpen, wasFull = [towerSide.now[@"full"] boolValue];
        NSView *room = towerMainPage().superview;
        if (!room || (!open && !was)) return;
        if (!towerSide) {
            towerSide = [TowerSidePanel new];
            towerSide.hidden = YES;
            towerSide.paper = paper;
            towerSide.appearance = scheme();
            towerSide.width = [now[@"width"] doubleValue];
            [room addSubview:towerSide];
            towerPanelListen();
            room.postsFrameChangedNotifications = YES;
            [NSNotificationCenter.defaultCenter addObserverForName:NSViewFrameDidChangeNotification object:room queue:nil usingBlock:^(NSNotification *note) { towerPanelLayout(); }];
        }
        if (open && towerSide.hidden) {
            towerPanelLayout();  // 这时还算收着，先摆到右沿外面，再从那儿滑进来
            towerSide.hidden = NO;
        }
        panelOpen = open;
        towerTheaterKeep(open ? towerWebs()[now[@"current"]].view : nil);
        if (open) {
            towerSide.now = now;
            [towerSide draw];
        }
        if (open != was) {
            slidePanel();
            towerPanelTellPage();
        } else if (open && wasFull != [now[@"full"] boolValue]) slidePanel();
        if (!open) {
            if (towerSide.window.firstResponder != towerMainPage()) [towerSide.window makeFirstResponder:towerMainPage()];
        }
        if (towerLocked()) towerLockRefresh();  // 锁着时新建的面板不能盖到锁上面
        if (towerQuiet) NSLog(@"Tower 浏览器面板 %d 标签 %lu 提示 %@ AI %@ %@ 铺满 %@ 宽 %.0f", open, (unsigned long)[now[@"tabs"] isKindOfClass:NSArray.class] ? [now[@"tabs"] count] : 0, now[@"notice"], now[@"agent"], now[@"doing"], now[@"full"], towerSide.frame.size.width);
    });
}

void towerPanelAddress(void) { dispatch_async(dispatch_get_main_queue(), ^{ if (panelOpen && !towerLocked()) [towerSide editAddress]; }); }

bool towerPanelHasFocus(void) {
    __block bool yes;
    void (^look)(void) = ^{
        NSResponder *at = towerSide.window.firstResponder;
        yes = panelOpen && [at isKindOfClass:NSView.class] && [(NSView *)at isDescendantOf:towerSide];
    };
    if (NSThread.isMainThread) look();
    else dispatch_sync(dispatch_get_main_queue(), look);
    return yes;
}

void towerPanelAsk(int ticket, const char *where, const char *name, const char *note, bool known) {
    NSString *site = @(where), *user = @(name), *problem = @(note);
    dispatch_async(dispatch_get_main_queue(), ^{
        void (^said)(NSString *, NSString *, const char *) = ^(NSString *who, NSString *word, const char *what) {
            towerPanelAsked(ticket, (char *)who.UTF8String, (char *)word.UTF8String, (char *)what);
        };
        if (towerQuiet || !towerSide.window || towerSide.window.attachedSheet) {
            NSLog(@"Tower 测试，不弹框: 存账号 %@", site);
            return said(@"", @"", "");
        }
        NSTextField *account = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 34, 280, 24)];
        NSSecureTextField *password = [[NSSecureTextField alloc] initWithFrame:NSMakeRect(0, 0, 280, 24)];
        account.placeholderString = @"账号";
        account.stringValue = user;
        password.placeholderString = known ? @"密码（不改就留空）" : @"密码";
        account.nextKeyView = password;
        NSView *form = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 280, 58)];
        [form addSubview:account];
        [form addSubview:password];
        NSAlert *alert = [NSAlert new];
        alert.messageText = [NSString stringWithFormat:@"%@ 的登录账号", site];
        alert.informativeText = [NSString stringWithFormat:@"%@%@只存进这台 Mac 的钥匙串，用在当前公司的登录空间。会话 AI 能用它登录，看不到密码。", problem, problem.length ? @"\n" : @""];
        alert.accessoryView = form;
        [alert addButtonWithTitle:@"保存"];
        [alert addButtonWithTitle:@"取消"].keyEquivalent = @"\e";
        if (known) [alert addButtonWithTitle:@"删除"].hasDestructiveAction = YES;
        alert.window.initialFirstResponder = user.length ? password : account;
        [alert beginSheetModalForWindow:towerSide.window completionHandler:^(NSModalResponse code) {
            said(account.stringValue, password.stringValue, code == NSAlertFirstButtonReturn ? "save" : code == NSAlertThirdButtonReturn ? "delete" : "");
        }];
    });
}
