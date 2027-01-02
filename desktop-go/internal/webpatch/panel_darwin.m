// 悬浮小窗的公共部分：小窗本身、屏幕在哪。
#import <Cocoa/Cocoa.h>
#include "_cgo_export.h"
#include "webpatch_darwin.h"

@implementation TowerPanel
- (instancetype)initWithSize:(NSSize)size {
    NSRect frame = NSMakeRect(0, 0, size.width, size.height);
    self = [super initWithContentRect:towerQuiet ? towerTestInside(frame) : frame
                            styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
                              backing:NSBackingStoreBuffered defer:YES];
    self.opaque = NO;
    self.backgroundColor = NSColor.clearColor;
    self.hasShadow = NO;
    self.level = NSFloatingWindowLevel;
    self.hidesOnDeactivate = NO;
    self.canHide = NO;
    self.releasedWhenClosed = NO;
    self.becomesKeyOnlyIfNeeded = YES;
    self.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary;
    if (towerQuiet) towerTestGuard(self);
    return self;
}
- (BOOL)canBecomeKeyWindow { return self.typing; }
- (void)setFrame:(NSRect)frame display:(BOOL)flag { [super setFrame:towerQuiet ? towerTestInside(frame) : frame display:flag]; }
- (void)setFrameOrigin:(NSPoint)at { [self setFrame:(NSRect){at, self.frame.size} display:YES]; }
@end

static TowerScreen describe(NSScreen *screen) {
    TowerScreen out = {0};
    if (!screen) return out;
    NSRect room = screen.visibleFrame;
    out.x = room.origin.x, out.y = room.origin.y, out.w = room.size.width, out.h = room.size.height;
    strlcpy(out.name, screen.localizedName.UTF8String ?: "", sizeof out.name);
    return out;
}

void towerWatchScreens(void) {
    [NSNotificationCenter.defaultCenter addObserverForName:NSApplicationDidChangeScreenParametersNotification object:nil queue:NSOperationQueue.mainQueue
                                                usingBlock:^(NSNotification *note) { towerScreensChanged(); }];
}

// 记着的那块屏拔掉了就用主屏，插回来又回去
TowerScreen towerScreenNamed(const char *name) {
    NSArray<NSScreen *> *all = towerScreens();
    for (NSScreen *screen in all)
        if ([screen.localizedName isEqualToString:@(name)]) return describe(screen);
    return describe(all.firstObject);
}

// 拖到屏幕边上时中心会略微出屏，取最近的那块，不能跳回主屏
TowerScreen towerScreenAt(double x, double y) {
    NSScreen *nearest;
    double least = INFINITY;
    for (NSScreen *screen in towerScreens()) {
        NSRect f = screen.frame;
        double away = hypot(MAX(MAX(NSMinX(f) - x, x - NSMaxX(f)), 0), MAX(MAX(NSMinY(f) - y, y - NSMaxY(f)), 0));
        if (away < least) least = away, nearest = screen;
    }
    return describe(nearest);
}
