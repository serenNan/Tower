// 菜单栏右上角的图标：在跑几个写在旁边，有事等你就亮橙点，点开是清单。
#import <Cocoa/Cocoa.h>
#include "_cgo_export.h"
#include "webpatch_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

@interface TowerTray : NSObject
@property(strong) NSStatusItem *item;
@end

@implementation TowerTray
- (void)pick:(NSMenuItem *)row { towerTrayPick((char *)[row.representedObject UTF8String]); }
@end

static TowerTray *tray;

static NSImage *trayIcon(BOOL online, BOOL waiting) {
    NSString *name = online ? @"antenna.radiowaves.left.and.right" : @"antenna.radiowaves.left.and.right.slash";
    NSImage *base = [[NSImage imageWithSystemSymbolName:name accessibilityDescription:@"Tower"]
        imageWithSymbolConfiguration:[NSImageSymbolConfiguration configurationWithPointSize:13.5 weight:NSFontWeightMedium]];
    if (!waiting) {
        base.template = YES;
        return base;
    }
    // 每次画的时候取前景色，菜单栏变深变浅都看得清
    NSImage *icon = [NSImage imageWithSize:NSMakeSize(base.size.width + 3, 16) flipped:NO drawingHandler:^BOOL(NSRect room) {
        NSRect box = NSMakeRect(0, (room.size.height - base.size.height) / 2, base.size.width, base.size.height);
        NSImage *tinted = [NSImage imageWithSize:base.size flipped:NO drawingHandler:^BOOL(NSRect all) {
            [base drawInRect:all];
            [NSColor.labelColor set];
            NSRectFillUsingOperation(all, NSCompositingOperationSourceAtop);
            return YES;
        }];
        [tinted drawInRect:box];
        [NSColor.systemOrangeColor setFill];
        [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(room.size.width - 5.5, room.size.height - 6, 5, 5)] fill];
        return YES;
    }];
    icon.accessibilityDescription = @"Tower，有事等你";
    return icon;
}

NSMenu *towerMenu(NSArray<NSDictionary *> *rows) {
    if (!tray) tray = [TowerTray new];
    NSMenu *menu = [NSMenu new];
    for (NSDictionary *one in rows) {
        NSString *label = one[@"label"], *path = one[@"path"];
        if (!label.length) {
            [menu addItem:NSMenuItem.separatorItem];
            continue;
        }
        NSMenuItem *row = [menu addItemWithTitle:label action:path.length ? @selector(pick:) : nil keyEquivalent:@""];
        row.target = tray;
        row.representedObject = path;
        row.state = [one[@"on"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
        if ([one[@"rows"] count]) row.submenu = towerMenu(one[@"rows"]);
    }
    return menu;
}

static void showTray(BOOL show, int count, BOOL online, BOOL waiting, NSArray<NSDictionary *> *rows) {
    if (!show) {
        if (tray.item) [NSStatusBar.systemStatusBar removeStatusItem:tray.item];
        tray.item = nil;
        return;
    }
    if (!tray.item) tray.item = [NSStatusBar.systemStatusBar statusItemWithLength:NSVariableStatusItemLength];
    tray.item.menu = towerMenu(rows);
    NSStatusBarButton *button = tray.item.button;
    button.image = trayIcon(online, waiting);
    button.imagePosition = NSImageLeading;
    button.font = [NSFont monospacedDigitSystemFontOfSize:12 weight:NSFontWeightMedium];
    button.title = online && count > 0 ? [NSString stringWithFormat:@" %d", count] : @"";
}

void towerShowTray(bool show, int count, bool online, bool waiting, const char *json) {
    NSData *raw = [NSData dataWithBytes:json length:strlen(json)];
    dispatch_async(dispatch_get_main_queue(), ^{
        NSArray *rows = [NSJSONSerialization JSONObjectWithData:raw options:0 error:nil];
        if (towerQuiet) {
            NSLog(@"测试，不碰菜单栏: 显示%d 在跑%d 连上%d 橙点%d %lu 行", show, count, online, waiting, (unsigned long)rows.count);
            towerTestPick();
        } else showTray(show, count, online, waiting, [rows isKindOfClass:NSArray.class] ? rows : @[]);
    });
}
