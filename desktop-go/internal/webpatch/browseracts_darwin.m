// 网页面板上的按钮、地址栏按键和「更多」菜单各做什么；面板怎么摆、怎么画见 browserpanel_darwin.m。
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browserpanel_darwin.h"
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>

@implementation TowerSidePanel (Acts)

- (void)add { towerPick("new", 0, nil); [self editAddress]; }
- (void)hide { towerPick("hide", 0, nil); }
- (void)goBack { towerPick("back", 0, nil); }
- (void)goForward { towerPick("forward", 0, nil); }
- (void)reloadOrStop { towerPick([self.now[@"loading"] boolValue] ? "stop" : "reload", 0, nil); }
- (void)retry { towerPick("go", 0, self.now[@"address"]); }
- (void)go { [self goTo:self.suggest.chosen ?: self.address.stringValue]; }
- (void)goTo:(NSString *)url {
    self.suggest.hidden = YES;
    [self.address abortEditing];
    towerPick("go", 0, url);
    [self.window makeFirstResponder:self.page.subviews.firstObject];
}
- (void)controlTextDidChange:(NSNotification *)note { towerPick("typed", 0, self.address.stringValue); }
- (void)controlTextDidEndEditing:(NSNotification *)note { self.suggest.hidden = YES; }
- (BOOL)control:(NSControl *)control textView:(NSTextView *)editor doCommandBySelector:(SEL)what {
    if (what == @selector(moveDown:)) return [self.suggest step:1];
    if (what == @selector(moveUp:)) return [self.suggest step:-1];
    if (what != @selector(cancelOperation:)) return NO;
    [self.address abortEditing];
    self.address.stringValue = self.now[@"address"];
    [self.window makeFirstResponder:self.page.subviews.firstObject];
    return YES;
}
- (void)fullOrBack { towerPick("full", 0, nil); }
- (void)floatSession { towerPick("float", 0, nil); }
- (void)openAnyway { [towerWebs()[self.now[@"current"]] trust]; [self retry]; }
- (void)fromChrome { towerPick("chrome", 0, nil); }
- (void)star { towerPick("star", 0, nil); }
- (void)dark { towerPick("dark", 0, nil); }
- (void)findInPage { [self.find open]; }
- (void)bigger { [towerWebs()[self.now[@"current"]].view zoom:1]; }
- (void)smaller { [towerWebs()[self.now[@"current"]].view zoom:-1]; }
- (void)usual { [towerWebs()[self.now[@"current"]].view zoom:0]; }
- (void)sayYes { towerPick("yes", 0, nil); }
- (void)sayNo { towerPick("no", 0, nil); }
- (void)toggleAgent { towerPick("agent", 0, nil); }
- (void)login { towerPick("login", 0, nil); }
- (void)pickCompany { towerPick("company", 0, self.company.indexOfSelectedItem > 0 ? self.company.titleOfSelectedItem : @""); }
- (void)editAddress { dispatch_async(dispatch_get_main_queue(), ^{ [self.window makeFirstResponder:self.address]; [self.address selectText:nil]; }); }
- (void)outside {
    NSURL *url = [NSURL URLWithString:self.now[@"address"]];
    if (url && !towerQuiet) [NSWorkspace.sharedWorkspace openURL:url];
}
- (void)accounts {
    if (towerQuiet) return;
    NSOpenPanel *choose = [NSOpenPanel openPanel];
    choose.message = @"选公司账号文件：停在 8090 登录页时替你登一次。只记住位置，不复制密码。";
    choose.allowedContentTypes = @[UTTypeJSON];
    [choose beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse said) {
        if (said == NSModalResponseOK) towerPick("accounts", 0, choose.URL.path);
    }];
}

- (void)showMore {
    NSMenu *menu = [NSMenu new];
    menu.autoenablesItems = NO;
    BOOL page = [self.now[@"address"] hasPrefix:@"http"];
    void (^add)(NSString *, SEL, BOOL) = ^(NSString *title, SEL action, BOOL on) {
        NSMenuItem *item = [menu addItemWithTitle:title action:action keyEquivalent:@""];
        item.target = self;
        item.enabled = on;
    };
    add([self.now[@"starred"] boolValue] ? @"从常用站里去掉" : @"加到常用站", @selector(star), page);
    add(@"在网页里找", @selector(findInPage), page);
    add(@"用系统浏览器打开", @selector(outside), page);
    [menu addItem:NSMenuItem.separatorItem];
    add(@"放大", @selector(bigger), page);
    add(@"缩小", @selector(smaller), page);
    add(@"原来大小", @selector(usual), page);
    add(@"白底网页画成深色", @selector(dark), YES);
    menu.itemArray.lastObject.state = [self.now[@"dark"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
    [menu addItem:NSMenuItem.separatorItem];
    add(@"存这个网站的账号…", @selector(login), page);
    add(@"选择公司账号文件…", @selector(accounts), YES);
    if ([self.now[@"chrome"] boolValue]) add(@"从 Chrome 带登录…", @selector(fromChrome), YES);
    if (![self.now[@"agent"] isEqual:@"off"]) {
        [menu addItem:NSMenuItem.separatorItem];
        add([self.now[@"agent"] isEqual:@"stopped"] ? @"允许会话 AI 操作网页" : @"停用会话 AI 操作网页", @selector(toggleAgent), YES);
    }
    [menu popUpMenuPositioningItem:nil atLocation:NSMakePoint(0, -4) inView:self.more];
}

@end
