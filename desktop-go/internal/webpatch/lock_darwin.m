// 上锁：把主窗口整个盖住，浮窗和小球收起来，验过指纹或密码再放开。
#import <Cocoa/Cocoa.h>
#import <LocalAuthentication/LocalAuthentication.h>
#import <WebKit/WebKit.h>
#include "_cgo_export.h"
#include "webpatch_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

static BOOL locked, asking;
static NSView *cover;

BOOL towerLocked(void) { return locked; }

bool towerCanLock(void) {
    if (towerQuiet) return true;
    return [[LAContext new] canEvaluatePolicy:LAPolicyDeviceOwnerAuthentication error:NULL];
}

static void ask(void);

@interface TowerCover : NSVisualEffectView
@end

@implementation TowerCover
- (void)mouseDown:(NSEvent *)event {}  // 不让点到下面去
- (void)rightMouseDown:(NSEvent *)event {}
- (void)scrollWheel:(NSEvent *)event {}
- (void)again:(id)sender { ask(); }
@end

static NSView *makeCover(void) {
    TowerCover *all = [TowerCover new];
    all.material = NSVisualEffectMaterialWindowBackground;
    all.blendingMode = NSVisualEffectBlendingModeWithinWindow;
    all.state = NSVisualEffectStateActive;
    all.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    NSImageView *mark = [NSImageView imageViewWithImage:[[NSImage imageWithSystemSymbolName:@"lock" accessibilityDescription:nil]
        imageWithSymbolConfiguration:[NSImageSymbolConfiguration configurationWithPointSize:30 weight:NSFontWeightMedium]]];
    mark.contentTintColor = NSColor.secondaryLabelColor;
    NSTextField *say = [NSTextField labelWithString:@"Tower 已上锁"];
    say.font = [NSFont systemFontOfSize:16 weight:NSFontWeightSemibold];
    NSButton *open = [NSButton buttonWithTitle:@"解锁" target:all action:@selector(again:)];
    open.controlSize = NSControlSizeLarge;
    open.keyEquivalent = @"\r";
    NSStackView *stack = [NSStackView stackViewWithViews:@[mark, say, open]];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.spacing = 14;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [all addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[[stack.centerXAnchor constraintEqualToAnchor:all.centerXAnchor], [stack.centerYAnchor constraintEqualToAnchor:all.centerYAnchor],
                                              [open.widthAnchor constraintGreaterThanOrEqualToConstant:96]]];
    return all;
}

// 盖着时右侧网页、小球可能又冒出来，每次都重新盖到最上面
void towerLockRefresh(void) {
    WKWebView *page = towerMainPage();
    NSView *room = page.superview;
    page.hidden = locked;
    towerSessionHide(locked);
    towerBallRefresh();
    if (!locked) {
        [cover removeFromSuperview];
        cover = nil;
        return;
    }
    if (!room) return;  // 窗口还没好，好了会再叫一次
    towerTheaterKeep(nil);
    if (!cover) cover = makeCover();
    cover.frame = room.bounds;
    if (room.subviews.lastObject != cover) [room addSubview:cover positioned:NSWindowAbove relativeTo:nil];
    if (![room.window.firstResponder isKindOfClass:NSButton.class]) [room.window makeFirstResponder:nil];
}

static NSTimeInterval refused;  // 上次取消是什么时候

static void answered(BOOL yes) {
    refused = yes ? 0 : NSProcessInfo.processInfo.systemUptime;
    asking = NO;
    if (towerQuiet) NSLog(@"Tower 解锁: %d", yes);
    if (!yes || !locked) return;
    locked = NO;
    towerLockRefresh();
    [towerMainPage().window makeFirstResponder:towerMainPage()];
    towerUnlocked();
}

static void ask(void) {
    if (!locked || asking) return;
    asking = YES;
    if (towerQuiet) {  // 系统的验证框会冒到用户的屏上：头一次当作取消，再点当作通过
        static int times;
        BOOL yes = times++ > 0;
        return dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 300 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ answered(yes); });
    }
    LAContext *check = [LAContext new];
    if (![check canEvaluatePolicy:LAPolicyDeviceOwnerAuthentication error:NULL]) return answered(YES);  // 后来取消了密码，别把自己关在外面
    [check evaluatePolicy:LAPolicyDeviceOwnerAuthentication localizedReason:@"解锁 Tower" reply:^(BOOL yes, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{ answered(yes); });
    }];
}

static void lockNow(void) {
    locked = YES;
    towerLockRefresh();
    ask();
}

void towerLock(void) { dispatch_async(dispatch_get_main_queue(), ^{ lockNow(); }); }

void towerLockWatch(void) {
    static NSDate *left;
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserverForName:NSApplicationDidResignActiveNotification object:nil queue:nil usingBlock:^(NSNotification *note) { if (!locked) left = NSDate.date; }];
    [center addObserverForName:NSApplicationDidBecomeActiveNotification object:nil queue:nil usingBlock:^(NSNotification *note) {
        // 验证框关掉时系统也算「切回来」：刚取消就别马上又弹
        if (locked) return NSProcessInfo.processInfo.systemUptime - refused > 1 ? ask() : (void)0;
        if (left && towerCameBack(-left.timeIntervalSinceNow)) lockNow();
        left = nil;
    }];
}

// 自动测试用：点一下盖着的那个「解锁」；假装离开了这么多秒又回来
void towerTestLock(double seconds) {
    if (seconds > 0) {
        if (towerCameBack(seconds)) lockNow();
        return;
    }
    NSLog(@"Tower 盖着: %d，网页藏着: %d", cover.superview && cover.superview.subviews.lastObject == cover, towerMainPage().hidden);
    ask();
}
