// 用着右侧网页时的快捷键：和 Chrome 一样；用户在 Tower 设置里改过的按改过的来。
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browserpanel_darwin.h"

static NSDictionary<NSString *, NSArray *> *custom;  // 主页面报来的：动作 → 按键写法

void towerPanelKeys(NSString *json) {
    NSDictionary *got = [NSJSONSerialization JSONObjectWithData:[json dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    if ([got isKindOfClass:NSDictionary.class] && got.count && got.count <= 40) custom = got;
}

// 写法和页面里的一致：C、A、M、S 是修饰键，加号后面是键名
static NSString *combo(NSEvent *event) {
    NSEventModifierFlags flags = event.modifierFlags;
    NSMutableString *all = [NSMutableString new];
    if (flags & NSEventModifierFlagControl) [all appendString:@"C"];
    if (flags & NSEventModifierFlagOption) [all appendString:@"A"];
    if (flags & NSEventModifierFlagCommand) [all appendString:@"M"];
    if (!all.length) return nil;
    if (flags & NSEventModifierFlagShift) [all appendString:@"S"];
    NSString *key = @{@48: @"Tab", @36: @"Enter", @123: @"ArrowLeft", @124: @"ArrowRight", @125: @"ArrowDown", @126: @"ArrowUp"}[@(event.keyCode)] ?: [event charactersByApplyingModifiers:0].lowercaseString;
    return [all stringByAppendingFormat:@"+%@", key];
}

static NSString *action(NSString *keys) {
    for (NSString *id in custom) if ([custom[id] isKindOfClass:NSArray.class] && [custom[id] containsObject:keys]) return id;
    if (custom) return nil;
    NSString *usual = @{@"M+t": @"newTab", @"M+w": @"closeTab", @"C+Tab": @"nextTab", @"CS+Tab": @"previousTab", @"M+l": @"address", @"M+f": @"webFind", @"MS+d": @"details", @"M+=": @"webUp", @"MS+=": @"webUp",
        @"M+-": @"webDown", @"M+0": @"webReset", @"M+r": @"reload", @"M+[": @"back", @"M+]": @"fwd"}[keys];
    int number = [keys hasPrefix:@"M+"] && keys.length == 3 ? [keys substringFromIndex:2].intValue : 0;
    return usual ?: number ? [NSString stringWithFormat:@"tab%d", number] : nil;
}

BOOL towerPanelAct(NSString *what) {
    TowerWeb *web = towerWebs()[towerSide.now[@"current"]];
    NSDictionary *plain = @{@"closeTab": @"close", @"reload": @"reload", @"back": @"back", @"fwd": @"forward"}, *zoom = @{@"webUp": @1, @"webDown": @-1, @"webReset": @0};
    if (plain[what]) towerPick([plain[what] UTF8String], [what isEqual:@"closeTab"] ? web.number : 0, nil);
    else if (zoom[what]) [web.view zoom:[zoom[what] intValue]];
    else if ([what isEqual:@"newTab"]) [towerSide add];
    else if ([what isEqual:@"nextTab"]) towerPick("step", 1, nil);
    else if ([what isEqual:@"previousTab"]) towerPick("step", -1, nil);
    else if ([what isEqual:@"address"]) [towerSide editAddress];
    else if ([what isEqual:@"webFind"]) [towerSide.find open];
    else if ([what isEqual:@"details"]) [towerSide showMore];
    else if ([what hasPrefix:@"tab"]) towerPick("step", 0, [what isEqual:@"tab9"] ? @"last" : [what substringFromIndex:3]);
    else return NO;
    return YES;
}

// Esc 一层一层退：联想、查找、网页自己的全屏，最后才是铺满窗口
static BOOL escape(BOOL here) {
    if (here && !towerSide.suggest.hidden) return towerSide.suggest.hidden = YES;
    if (here && !towerSide.find.hidden) { [towerSide.find shut]; return YES; }
    if (here && towerWebs()[towerSide.now[@"current"]].view.fullscreen) return NO;
    if (![towerSide.now[@"full"] boolValue]) return NO;
    towerPick("full", 0, nil);
    return YES;
}

void towerPanelListen(void) {
    [NSEvent addLocalMonitorForEventsMatchingMask:NSEventMaskKeyDown handler:^NSEvent *(NSEvent *event) {
        if (!towerSide.window || event.window != towerSide.window || event.window.attachedSheet || !towerPanelIsOpen() || towerLocked()) return event;
        id at = event.window.firstResponder;
        if ([at respondsToSelector:@selector(hasMarkedText)] && [at hasMarkedText]) return event;  // 输入法正在选字
        BOOL here = towerPanelHasFocus();
        if (event.keyCode == 53) return escape(here) ? nil : event;
        NSString *keys = here ? combo(event) : nil, *what = keys ? action(keys) : nil;
        return what && towerPanelAct(what) ? nil : event;
    }];
}
