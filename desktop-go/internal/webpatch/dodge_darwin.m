// 智能避让的眼睛：鼠标在哪、球底下是不是按钮、正打字的光标在哪。怎么让由 core.Dodge 定。没打开时什么都不听。
#import <ApplicationServices/ApplicationServices.h>
#include "_cgo_export.h"
#import "ball_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

static BOOL wantDodge, on;
static NSArray *ears;
static id switched;
static NSTimer *watch;
static double pace;

// 辅助功能那边原点在主屏左上角、往下为正，换成窗口用的
static CGFloat top(void) { return CGRectGetHeight(CGDisplayBounds(CGMainDisplayID())); }

static NSRect flip(CGRect r) { return NSMakeRect(r.origin.x, top() - CGRectGetMaxY(r), r.size.width, r.size.height); }

static id value(AXUIElementRef one, CFStringRef what) {
    CFTypeRef found = NULL;
    return one && AXUIElementCopyAttributeValue(one, what, &found) == kAXErrorSuccess ? CFBridgingRelease(found) : nil;
}

static AXUIElementRef element(id one) { return one && CFGetTypeID((__bridge CFTypeRef)one) == AXUIElementGetTypeID() ? (__bridge AXUIElementRef)one : NULL; }

static NSRect frameOf(AXUIElementRef one) {
    id at = value(one, kAXPositionAttribute), size = value(one, kAXSizeAttribute);
    CGRect r = CGRectZero;
    if (!at || !size || !AXValueGetValue((__bridge AXValueRef)at, kAXValueCGPointType, &r.origin) || !AXValueGetValue((__bridge AXValueRef)size, kAXValueCGSizeType, &r.size)) return NSZeroRect;
    return flip(r);
}

static BOOL small(NSRect r) { return r.size.width >= 8 && r.size.height >= 8 && r.size.width <= 520 && r.size.height <= 160; }

static NSSet *words(NSString *all) { return [NSSet setWithArray:[all componentsSeparatedByString:@" "]]; }

// 大片的编辑区只避开光标那一小块；问不到光标就避开小输入框整个
static NSRect typing(AXUIElementRef app) {
    NSSet *kinds = words(@"AXTextField AXTextArea AXSearchField AXComboBox");
    id focus = value(app, kAXFocusedUIElementAttribute);
    AXUIElementRef one = element(focus);
    if (!one) return NSZeroRect;
    id range = value(one, kAXSelectedTextRangeAttribute);
    Boolean settable = false;
    if (![kinds containsObject:value(one, kAXRoleAttribute) ?: @""] && !(range && AXUIElementIsAttributeSettable(one, kAXValueAttribute, &settable) == kAXErrorSuccess && settable)) return NSZeroRect;
    CFTypeRef bounds = NULL;
    CGRect caret = CGRectZero;
    if (range && AXUIElementCopyParameterizedAttributeValue(one, kAXBoundsForRangeParameterizedAttribute, (__bridge CFTypeRef)range, &bounds) == kAXErrorSuccess) {
        AXValueGetValue(bounds, kAXValueCGRectType, &caret);
        CFRelease(bounds);
    }
    if (caret.size.height > 0) {
        NSRect r = flip(caret);
        CGFloat w = MAX(r.size.width, 24), h = MAX(r.size.height, 22);
        return NSMakeRect(NSMidX(r) - w / 2, NSMidY(r) - h / 2, w, h);
    }
    NSRect whole = frameOf(one);
    return small(whole) ? whole : NSZeroRect;
}

// 按钮里最上面那层常是文字或图，往外找几层
static NSRect control(AXUIElementRef app, NSPoint home, NSPoint pointer) {
    static NSSet *kinds;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ kinds = words(@"AXButton AXLink AXTextField AXTextArea AXSearchField AXComboBox AXPopUpButton AXMenuButton AXCheckBox AXRadioButton AXMenuItem AXMenuBarItem "
                               "AXTabButton AXSlider AXIncrementor AXDisclosureTriangle AXSegmentedControl AXColorWell AXDateField AXSwitch"); });
    NSPoint spots[] = {home, NSMakePoint((home.x + pointer.x) / 2, (home.y + pointer.y) / 2)};
    for (int i = 0; i < 2; i++) {
        AXUIElementRef hit = NULL;
        if (AXUIElementCopyElementAtPosition(app, spots[i].x, top() - spots[i].y, &hit) != kAXErrorSuccess || !hit) continue;
        id one = CFBridgingRelease(hit);
        if ([value(element(value((__bridge AXUIElementRef)one, kAXWindowAttribute)), kAXTitleAttribute) isEqual:@"Tower Voice Ball"]) continue;
        for (int up = 0; up < 4 && element(one); up++) {
            if ([kinds containsObject:value(element(one), kAXRoleAttribute) ?: @""]) {
                NSRect at = frameOf(element(one));
                if (small(at)) return at;
            }
            one = value(element(one), kAXParentAttribute);
        }
    }
    return NSZeroRect;
}

// 没给辅助功能权限时，只能避开最前面那个窗口的标题栏
static NSRect chrome(pid_t pid) {
    NSArray *all = CFBridgingRelease(CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID));
    for (NSDictionary *one in all) {
        CGRect r;
        if ([one[(id)kCGWindowOwnerPID] intValue] != pid || [one[(id)kCGWindowLayer] intValue] || !CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)one[(id)kCGWindowBounds], &r)) continue;
        if (r.size.width < 120 || r.size.height < 80) continue;
        r.size.height = 36;
        return flip(r);
    }
    return NSZeroRect;
}

static TowerRect rect(NSRect r) { return (TowerRect){r.origin.x, r.origin.y, r.size.width, r.size.height}; }

static void evaluate(BOOL force);

static void every(double seconds) {
    if (pace == seconds) return;
    pace = seconds;
    [watch invalidate];
    watch = seconds ? [NSTimer scheduledTimerWithTimeInterval:seconds repeats:YES block:^(NSTimer *timer) { evaluate(NO); }] : nil;
}


// 只问别的程序，不碰小球；home 是球心
static TowerDodgeSeen look(TowerDodgeSeen seen, pid_t front, BOOL near, NSPoint home) {
    if (!seen.trusted) {
        if (near) seen.chrome = rect(chrome(front));
        return seen;
    }
    AXUIElementRef app = AXUIElementCreateApplication(front);
    AXUIElementSetMessagingTimeout(app, .1);
    seen.typing = rect(typing(app));
    if (near) seen.control = rect(control(app, home, NSMakePoint(seen.x, seen.y)));
    CFRelease(app);
    return seen;
}

static void decide(TowerDodgeSeen seen, BOOL near) {
    if (!on) return;
    seen.busy = seen.busy || towerBall.dragging || towerBall.unfolded || towerBall.sliding || towerFlying();  // 问的工夫里可能变了
    towerDodgeStep(seen);
    every(near ? .08 : seen.typing.w ? .5 : 0);  // 鼠标不在附近、也没在打字，就不看了
}

static void evaluate(BOOL force) {
    static BOOL looking;
    if (looking) return;
    TowerBall *ball = towerBall;
    NSPoint pointer = NSEvent.mouseLocation;
    BOOL near = towerDodgeNear(pointer.x, pointer.y);
    if (!on || (!near && !force && pace < .5)) return every(0);
    BOOL busy = ball.dragging || ball.unfolded || ball.sliding || towerFlying() || NSEvent.pressedMouseButtons || (NSEvent.modifierFlags & (NSEventModifierFlagOption | NSEventModifierFlagCommand));
    TowerDodgeSeen seen = {.x = pointer.x, .y = pointer.y, .busy = busy, .trusted = AXIsProcessTrusted()};
    pid_t front = NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier;
    if (busy || !front) return decide(seen, near);
    NSPoint home = ball.center;
    if (front == getpid()) return decide(look(seen, front, near, home), near);  // 问自己只能在界面线程
    looking = YES;
    // 对方卡着时回得慢，别把界面也拖住
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        TowerDodgeSeen found = look(seen, front, near, home);
        dispatch_async(dispatch_get_main_queue(), ^{
            looking = NO;
            decide(found, near);
        });
    });
}

void towerDodgeRun(BOOL run) {
    run = run && wantDodge && !towerQuiet;
    if (run == on) return;
    on = run;
    for (id one in ears) [NSEvent removeMonitor:one];
    ears = nil;
    if (switched) [NSWorkspace.sharedWorkspace.notificationCenter removeObserver:switched];
    switched = nil;
    if (!on) return every(0);
    void (^moved)(void) = ^{
        NSPoint at = NSEvent.mouseLocation;
        if (pace != .08 && towerDodgeNear(at.x, at.y)) every(.08);
    };
    // 点了别处、换了软件，焦点才会变
    void (^clicked)(void) = ^{ dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 50 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ evaluate(YES); }); };
    ears = @[[NSEvent addGlobalMonitorForEventsMatchingMask:NSEventMaskMouseMoved handler:^(NSEvent *event) { moved(); }],
             [NSEvent addLocalMonitorForEventsMatchingMask:NSEventMaskMouseMoved handler:^NSEvent *(NSEvent *event) { moved(); return event; }],
             [NSEvent addGlobalMonitorForEventsMatchingMask:NSEventMaskLeftMouseUp handler:^(NSEvent *event) { clicked(); }],
             [NSEvent addLocalMonitorForEventsMatchingMask:NSEventMaskLeftMouseUp handler:^NSEvent *(NSEvent *event) { clicked(); return event; }]];
    switched = [NSWorkspace.sharedWorkspace.notificationCenter addObserverForName:NSWorkspaceDidActivateApplicationNotification object:nil queue:nil
                                                                      usingBlock:^(NSNotification *note) { clicked(); }];
}

void towerSetDodge(bool want) {
    dispatch_async(dispatch_get_main_queue(), ^{
        wantDodge = want;
        if (!want) {
            towerDodgeRun(NO);
            towerDodgeHome();
        }
        [towerBall refresh];
    });
}
