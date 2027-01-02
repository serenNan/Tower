// Wails 自带的程序、编辑、窗口三个菜单写死了英文，摆上来时换成中文。
#import <Cocoa/Cocoa.h>
#include "webpatch_darwin.h"

static NSString *chinese(NSString *title) {
    static NSDictionary *words;
    if (!words) words = @{
        @"Hide Others": @"隐藏其他", @"Show All": @"全部显示",
        @"Edit": @"编辑", @"Undo": @"撤销", @"Redo": @"重做", @"Cut": @"剪切", @"Copy": @"拷贝", @"Paste": @"粘贴",
        @"Paste and Match Style": @"粘贴并匹配样式", @"Delete": @"删除", @"Select All": @"全选",
        @"Speech": @"语音", @"Start Speaking": @"开始朗读", @"Stop Speaking": @"停止朗读",
        @"Window": @"窗口", @"Minimize": @"最小化", @"Zoom": @"缩放", @"Full Screen": @"全屏"};
    if (words[title]) return words[title];
    NSDictionary *verbs = @{@"About ": @"关于 ", @"Hide ": @"隐藏 ", @"Quit ": @"退出 "};
    for (NSString *verb in verbs)
        if ([title hasPrefix:verb]) return [verbs[verb] stringByAppendingString:[title substringFromIndex:verb.length]];
    return title;
}

static void translate(NSMenu *menu) {
    for (NSMenuItem *item in menu.itemArray) {
        item.title = chinese(item.title);
        if (!item.submenu) continue;
        item.submenu.title = chinese(item.submenu.title);  // 菜单栏上显示的是这个
        translate(item.submenu);
    }
}

static NSString *listed(NSMenu *menu) {
    NSMutableArray *names = [NSMutableArray array];
    for (NSMenuItem *item in menu.itemArray)
        if (!item.separatorItem && !item.hidden) [names addObject:item.submenu ? [NSString stringWithFormat:@"%@[%@]", item.submenu.title, listed(item.submenu)] : item.title];
    return [names componentsJoinedByString:@","];
}

@interface TowerMenuWords : NSObject
@end

@implementation TowerMenuWords
// 勾选变了 Wails 会整份重摆，所以每次换菜单都翻一遍
- (void)observeValueForKeyPath:(NSString *)path ofObject:(id)app change:(NSDictionary *)change context:(void *)context {
    translate(NSApp.mainMenu);
    if (towerQuiet && NSApp.mainMenu) NSLog(@"Tower 菜单 %@", listed(NSApp.mainMenu));
}
@end

void towerMenuInChinese(void) {
    static TowerMenuWords *words;
    [NSNotificationCenter.defaultCenter addObserverForName:NSApplicationWillFinishLaunchingNotification object:nil queue:nil usingBlock:^(NSNotification *note) {
        words = [TowerMenuWords new];
        [NSApp addObserver:words forKeyPath:@"mainMenu" options:NSKeyValueObservingOptionInitial context:NULL];
    }];
}
