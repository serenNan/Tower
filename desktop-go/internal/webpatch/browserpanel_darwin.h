// 网页面板内部几块共用的声明；对外的见 browser_darwin.h。
#import "browser_darwin.h"

enum { RowHeight = 40, MarksHeight = 30, NoticeHeight = 40, LeastPanel = 320, LeastMain = 360 };

// 标签：整块可点，鼠标移上来或选中时才显出关闭
@interface TowerTab : NSControl
@property int number;
@property BOOL current;
@property NSTextField *name;
@property NSButton *shut;
- (instancetype)initWithNumber:(int)number;
@end

// 左边那条细线：拖着改宽
@interface TowerGrip : NSView
@end

// 书签栏、地址栏底下的联想、网页内查找，见 browserbars_darwin.m
@interface TowerMarks : NSView
- (void)fill:(NSArray<NSDictionary *> *)marks;
@end

@class TowerGuess;
@interface TowerSuggest : NSVisualEffectView
- (void)fill:(NSArray *)marks;
- (void)light:(TowerGuess *)which;
- (NSString *)chosen;
- (BOOL)step:(int)way;  // 上下键挑一个；没开着返回 NO
@end

@interface TowerFind : NSVisualEffectView <NSTextFieldDelegate>
@property NSTextField *field;
- (void)open;
- (void)shut;
@end

@interface TowerSidePanel : NSView <NSTextFieldDelegate>
@property NSStackView *tabs, *top;
@property NSTextField *address, *notice, *hint, *doing;
@property NSButton *back, *forward, *reload, *yes, *no, *more, *again, *risk, *full, *float_;
@property TowerMarks *marks;
@property TowerSuggest *suggest;
@property TowerFind *find;
@property TowerGrip *grip;
@property NSLayoutConstraint *marksHeight;
@property NSPopUpButton *company;
@property NSView *page, *noticeRow, *pill, *lost;
@property NSLayoutConstraint *noticeHeight;
@property NSDictionary *now;
@property CGFloat width;
@property NSColor *paper;  // 主页面的底色
- (void)draw;
- (void)fillMarks;
@property int shown;  // 上次画的是哪个标签
@end

// 按钮和菜单各做什么，见 browseracts_darwin.m
@interface TowerSidePanel (Acts)
- (void)editAddress;
- (void)goTo:(NSString *)url;
- (void)add;
- (void)showMore;
@end

extern TowerSidePanel *towerSide;
NSArray *towerMarksNow(void);
BOOL towerPanelIsOpen(void);
bool towerPanelHasFocus(void);
void towerPanelListen(void);
BOOL towerPanelAct(NSString *what);  // 照快捷键的动作做一次
void towerPick(const char *op, int id, NSString *said);  // 告诉 internal/browser 用户点了什么
NSButton *towerIconButton(NSString *symbol, NSString *tip, id target, SEL action);
NSStackView *towerRow(NSArray *views);
