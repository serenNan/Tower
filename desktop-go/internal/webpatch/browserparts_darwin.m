// 网页面板的小零件：图标按钮、标签、拖宽的细线。
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browserpanel_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

void towerPick(const char *op, int id, NSString *said) { towerBrowserPick((char *)op, id, (char *)(said ?: @"").UTF8String); }

NSButton *towerIconButton(NSString *symbol, NSString *tip, id target, SEL action) {
    NSButton *b = [NSButton buttonWithImage:[NSImage imageWithSystemSymbolName:symbol accessibilityDescription:tip] target:target action:action];
    b.bezelStyle = NSBezelStyleAccessoryBarAction;
    b.showsBorderOnlyWhileMouseInside = YES;
    b.toolTip = tip;
    [b.widthAnchor constraintEqualToConstant:30].active = YES;
    [b.heightAnchor constraintEqualToConstant:30].active = YES;
    return b;
}

NSStackView *towerRow(NSArray *views) {
    NSStackView *s = [NSStackView stackViewWithViews:views];
    s.spacing = 4;
    s.edgeInsets = NSEdgeInsetsMake(0, 8, 0, 8);
    s.alignment = NSLayoutAttributeCenterY;
    s.translatesAutoresizingMaskIntoConstraints = NO;
    return s;
}

@implementation TowerTab {
    BOOL _over;
}
- (instancetype)initWithNumber:(int)number {
    self = [super initWithFrame:NSZeroRect];
    self.number = number;
    self.wantsLayer = YES;
    self.layer.cornerRadius = 7;
    self.name = [NSTextField labelWithString:@""];
    self.name.font = [NSFont systemFontOfSize:12];
    self.name.lineBreakMode = NSLineBreakByTruncatingTail;
    [self.name setContentCompressionResistancePriority:1 forOrientation:NSLayoutConstraintOrientationHorizontal];
    self.shut = [NSButton buttonWithImage:[NSImage imageWithSystemSymbolName:@"xmark" accessibilityDescription:@"关闭标签"] target:self action:@selector(close)];
    self.shut.bordered = NO;
    self.shut.symbolConfiguration = [NSImageSymbolConfiguration configurationWithPointSize:9 weight:NSFontWeightMedium];
    self.shut.contentTintColor = NSColor.secondaryLabelColor;
    self.shut.toolTip = @"关闭标签";
    for (NSView *v in @[self.name, self.shut]) {
        v.translatesAutoresizingMaskIntoConstraints = NO;
        [self addSubview:v];
        [v.centerYAnchor constraintEqualToAnchor:self.centerYAnchor].active = YES;
    }
    NSLayoutConstraint *usual = [self.widthAnchor constraintEqualToConstant:160];
    usual.priority = 400;  // 挤不下就一起缩
    [NSLayoutConstraint activateConstraints:@[
        [self.name.leadingAnchor constraintEqualToAnchor:self.leadingAnchor constant:10], [self.name.trailingAnchor constraintEqualToAnchor:self.shut.leadingAnchor constant:-2],
        [self.shut.trailingAnchor constraintEqualToAnchor:self.trailingAnchor constant:-4], [self.shut.widthAnchor constraintEqualToConstant:20], [self.shut.heightAnchor constraintEqualToConstant:20],
        [self.heightAnchor constraintEqualToConstant:30], [self.widthAnchor constraintGreaterThanOrEqualToConstant:72], usual]];
    [self addTrackingArea:[[NSTrackingArea alloc] initWithRect:NSZeroRect options:NSTrackingMouseEnteredAndExited | NSTrackingActiveInKeyWindow | NSTrackingInVisibleRect owner:self userInfo:nil]];
    self.accessibilityRole = NSAccessibilityRadioButtonRole;
    return self;
}
- (BOOL)isAccessibilityElement { return YES; }
- (NSString *)accessibilityLabel { return self.name.stringValue; }
- (BOOL)accessibilityPerformPress { towerPick("tab", self.number, nil); return YES; }
- (BOOL)wantsUpdateLayer { return YES; }
- (void)updateLayer {
    self.layer.backgroundColor = (self.current ? [NSColor.labelColor colorWithAlphaComponent:.1] : _over ? [NSColor.labelColor colorWithAlphaComponent:.05] : NSColor.clearColor).CGColor;
    self.name.textColor = self.current ? NSColor.labelColor : NSColor.secondaryLabelColor;
    self.shut.hidden = !self.current && !_over;
}
- (void)mouseEntered:(NSEvent *)e { _over = YES; self.needsDisplay = YES; }
- (void)mouseExited:(NSEvent *)e { _over = NO; self.needsDisplay = YES; }
- (void)mouseDown:(NSEvent *)e { towerPick("tab", self.number, nil); }
- (void)otherMouseUp:(NSEvent *)e { if (e.buttonNumber == 2) [self close]; }
- (void)close { towerPick("close", self.number, nil); }
@end

@implementation TowerGrip
- (void)resetCursorRects { [self addCursorRect:self.bounds cursor:NSCursor.resizeLeftRightCursor]; }
- (void)drawRect:(NSRect)dirty {
    [NSColor.separatorColor setFill];
    NSRectFill(NSMakeRect(0, 0, 1, self.bounds.size.height));
}
- (void)mouseDown:(NSEvent *)event {
    CGFloat from = event.locationInWindow.x, width = towerSide.width;
    while (YES) {
        NSEvent *next = [self.window nextEventMatchingMask:NSEventMaskLeftMouseDragged | NSEventMaskLeftMouseUp];
        if (!next || next.type == NSEventTypeLeftMouseUp) break;
        towerSide.width = width + from - next.locationInWindow.x;
        towerPanelLayout();
    }
    towerSide.width = towerSide.frame.size.width;
    towerPick("width", towerSide.width, nil);
}
@end

