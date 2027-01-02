// 网页里的视频点了全屏：把这一页搬进占满屏幕的窗口，退出时原样搬回去，Tower 自己的布局不动。
// 不用系统的全屏：那会把整个 Tower 挪到另一个桌面，左边的会话也跟着不见。
#include "webpatch_darwin.h"
#import "browserpanel_darwin.h"

@interface TowerTheater : NSWindow
@property TowerChromiumView *page;
@property NSView *home;
@property NSWindow *desk;
@end

static TowerTheater *stage;

@implementation TowerTheater
- (BOOL)canBecomeKeyWindow { return YES; }
- (BOOL)canBecomeMainWindow { return YES; }
// 按 Esc 一定能退出，不先问网页；输入法正在选字时，Esc 是给输入法的
- (void)sendEvent:(NSEvent *)event {
    id at = self.firstResponder;
    BOOL typing = [at respondsToSelector:@selector(hasMarkedText)] && [at hasMarkedText];
    if (event.type == NSEventTypeKeyDown && event.keyCode == 53 && !typing) [self.page leaveFullscreen];
    else [super sendEvent:event];
}
// 切回主窗口、拔了显示器：回到右侧原处
- (void)give { [self.page leaveFullscreen]; }
@end

BOOL towerTheaterHolds(NSView *page) { return stage && stage.page == page; }

void towerTheaterClose(NSView *page) {
    if (!towerTheaterHolds(page)) return;
    TowerTheater *old = stage;
    stage = nil;
    [NSNotificationCenter.defaultCenter removeObserver:old];
    BOOL front = old.keyWindow;
    if (page.superview == old.contentView) {
        page.frame = old.home.bounds;
        [old.home addSubview:page];
    }
    NSApp.presentationOptions = NSApplicationPresentationDefault;
    [old orderOut:nil];
    if (towerQuiet) NSLog(@"Tower 网页退出全屏");
    if (front && !towerQuiet) [old.desk makeKeyAndOrderFront:nil];
}

// 换到别的标签、收起面板：占着屏幕的那一页先退回来
void towerTheaterKeep(NSView *page) {
    TowerChromiumView *old = stage.page;
    if (!old || old == page) return;
    [old leaveFullscreen];
    towerTheaterClose(old);
}

void towerTheater(TowerChromiumView *page, BOOL full) {
    if (!full) return towerTheaterClose(page);
    NSScreen *screen = page.window.screen;
    if (stage || !towerWebShown(page) || !screen) return;
    TowerTheater *made = [[TowerTheater alloc] initWithContentRect:screen.frame styleMask:NSWindowStyleMaskBorderless backing:NSBackingStoreBuffered defer:NO];
    if (towerQuiet) towerTestGuard(made);
    made.releasedWhenClosed = NO;
    made.backgroundColor = NSColor.blackColor;
    made.collectionBehavior = NSWindowCollectionBehaviorFullScreenAuxiliary;
    made.page = page;
    made.home = page.superview;
    made.desk = page.window;
    stage = made;
    NSRect room = {NSZeroPoint, screen.frame.size};
    room.size.height -= screen.safeAreaInsets.top;  // 刘海那一条留黑，免得挡住网页顶上的按钮
    page.frame = room;
    [made.contentView addSubview:page];
    if (towerQuiet) [made orderFrontRegardless];
    else {
        [made makeKeyAndOrderFront:nil];
        NSApp.presentationOptions = NSApplicationPresentationAutoHideDock | NSApplicationPresentationAutoHideMenuBar;
    }
    [made makeFirstResponder:page];
    if (towerQuiet) NSLog(@"Tower 网页占满屏幕 %.0f", made.frame.size.width);
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserver:made selector:@selector(give) name:NSWindowDidBecomeKeyNotification object:made.desk];
    [center addObserver:made selector:@selector(give) name:NSApplicationDidChangeScreenParametersNotification object:nil];
}
