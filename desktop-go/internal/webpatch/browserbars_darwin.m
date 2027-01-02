// 网页面板的三条附加栏：书签栏、地址栏底下的联想、网页内查找。
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browserpanel_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

static NSArray *list(const char *json) {
    id got = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:json length:strlen(json)] options:0 error:nil];
    return [got isKindOfClass:NSArray.class] ? got : @[];
}
static NSImage *folder(void) { return [NSImage imageWithSystemSymbolName:@"folder" accessibilityDescription:@"文件夹"]; }

// 书签栏：放得下的一个个摆，放不下的收进最右边的「»」
@implementation TowerMarks {
    NSArray<NSDictionary *> *_all;
    NSButton *_rest;
}
- (void)fill:(NSArray<NSDictionary *> *)marks {
    for (NSView *old in self.subviews.copy) [old removeFromSuperview];
    _all = marks;
    [marks enumerateObjectsUsingBlock:^(NSDictionary *one, NSUInteger i, BOOL *stop) {
        if (i >= 60) return (void)(*stop = YES);  // 再多也摆不下
        NSButton *b = [NSButton buttonWithTitle:one[@"title"] target:self action:@selector(tap:)];
        b.bezelStyle = NSBezelStyleAccessoryBarAction;
        b.showsBorderOnlyWhileMouseInside = YES;
        b.font = [NSFont systemFontOfSize:12];
        b.lineBreakMode = NSLineBreakByTruncatingTail;
        b.tag = i;
        b.toolTip = one[@"url"] ?: one[@"title"];
        if (!one[@"url"]) {
            b.image = folder();
            b.imagePosition = NSImageLeading;
        }
        if ([one[@"own"] boolValue]) {
            b.menu = [NSMenu new];
            NSMenuItem *away = [b.menu addItemWithTitle:@"从常用站里去掉" action:@selector(away:) keyEquivalent:@""];
            away.target = self;
            away.representedObject = one[@"url"];
        }
        [self addSubview:b];
    }];
    _rest = towerIconButton(@"chevron.right.2", @"其余书签", self, @selector(showRest));
    _rest.translatesAutoresizingMaskIntoConstraints = YES;
    [self addSubview:_rest];
    self.needsLayout = YES;
}
- (void)layout {
    [super layout];
    CGFloat x = 8, most = self.bounds.size.width - 8 - 32;
    BOOL full = NO;
    for (NSButton *b in self.subviews) {
        if (b == _rest) continue;
        CGFloat width = MIN(ceil(b.intrinsicContentSize.width) + 4, 150);
        full = full || x + width > most;
        b.hidden = full;
        b.frame = NSMakeRect(x, 1, width, 28);
        if (!full) x += width + 2;
    }
    _rest.hidden = !full && _all.count + 1 == self.subviews.count;
    _rest.frame = NSMakeRect(self.bounds.size.width - 36, 0, 30, 30);
}
- (NSMenu *)menuFor:(NSArray<NSDictionary *> *)marks {
    NSMenu *menu = [NSMenu new];
    for (NSDictionary *one in marks) {
        NSString *title = one[@"title"];
        NSMenuItem *item = [menu addItemWithTitle:title.length > 50 ? [[title substringToIndex:50] stringByAppendingString:@"…"] : title action:nil keyEquivalent:@""];
        if (one[@"url"]) {
            item.action = @selector(pick:);
            item.target = self;
            item.representedObject = one[@"url"];
        } else {
            item.image = folder();
            item.submenu = [self menuFor:one[@"children"]];
        }
    }
    if (!marks.count) [menu addItemWithTitle:@"空的" action:nil keyEquivalent:@""];
    return menu;
}
- (void)go:(NSString *)url { towerPick(NSEvent.modifierFlags & NSEventModifierFlagCommand ? "aside" : "go", 0, url); }
- (void)tap:(NSButton *)b {
    NSDictionary *one = _all[b.tag];
    if (one[@"url"]) return [self go:one[@"url"]];
    [[self menuFor:one[@"children"]] popUpMenuPositioningItem:nil atLocation:NSMakePoint(0, b.bounds.size.height + 4) inView:b];
}
- (void)pick:(NSMenuItem *)item { [self go:item.representedObject]; }
- (void)away:(NSMenuItem *)item { towerPick("unstar", 0, item.representedObject); }
- (void)showRest {
    NSUInteger shown = 0;
    for (NSView *b in self.subviews) if (b != _rest && !b.hidden) shown++;
    [[self menuFor:[_all subarrayWithRange:NSMakeRange(shown, _all.count - shown)]] popUpMenuPositioningItem:nil atLocation:NSMakePoint(0, 34) inView:_rest];
}
- (BOOL)isFlipped { return YES; }
@end

// 联想的一行：标题在前，网址跟在后面淡一点
@interface TowerGuess : NSControl
@property NSString *url;
@property BOOL on;
@end

@implementation TowerGuess
- (instancetype)initWithMark:(NSDictionary *)mark {
    self = [super initWithFrame:NSZeroRect];
    self.url = mark[@"url"];
    self.wantsLayer = YES;
    self.layer.cornerRadius = 6;
    NSString *title = [mark[@"title"] length] ? mark[@"title"] : self.url;
    NSMutableAttributedString *said = [[NSMutableAttributedString alloc] initWithString:title attributes:@{NSForegroundColorAttributeName: NSColor.labelColor}];
    if (title != self.url) [said appendAttributedString:[[NSAttributedString alloc] initWithString:[@"  " stringByAppendingString:self.url] attributes:@{NSForegroundColorAttributeName: NSColor.secondaryLabelColor}]];
    [said addAttribute:NSFontAttributeName value:[NSFont systemFontOfSize:12.5] range:NSMakeRange(0, said.length)];
    NSTextField *line = [NSTextField labelWithAttributedString:said];
    line.lineBreakMode = NSLineBreakByTruncatingTail;
    line.translatesAutoresizingMaskIntoConstraints = NO;
    [line setContentCompressionResistancePriority:1 forOrientation:NSLayoutConstraintOrientationHorizontal];
    [self addSubview:line];
    [NSLayoutConstraint activateConstraints:@[[line.leadingAnchor constraintEqualToAnchor:self.leadingAnchor constant:10], [line.trailingAnchor constraintEqualToAnchor:self.trailingAnchor constant:-10],
        [line.centerYAnchor constraintEqualToAnchor:self.centerYAnchor], [self.heightAnchor constraintEqualToConstant:32]]];
    [self addTrackingArea:[[NSTrackingArea alloc] initWithRect:NSZeroRect options:NSTrackingMouseEnteredAndExited | NSTrackingActiveInKeyWindow | NSTrackingInVisibleRect owner:self userInfo:nil]];
    self.accessibilityElement = YES;
    self.accessibilityRole = NSAccessibilityButtonRole;
    self.accessibilityLabel = said.string;
    return self;
}
- (BOOL)wantsUpdateLayer { return YES; }
- (void)updateLayer { self.layer.backgroundColor = (self.on ? [NSColor.labelColor colorWithAlphaComponent:.1] : NSColor.clearColor).CGColor; }
- (void)mouseEntered:(NSEvent *)e { [(TowerSuggest *)self.superview.superview light:self]; }
- (void)mouseDown:(NSEvent *)e { [towerSide goTo:self.url]; }
- (BOOL)accessibilityPerformPress { [towerSide goTo:self.url]; return YES; }
@end

@implementation TowerSuggest {
    NSStackView *_rows;
}
- (instancetype)init {
    self = [super initWithFrame:NSZeroRect];
    self.material = NSVisualEffectMaterialMenu;
    self.blendingMode = NSVisualEffectBlendingModeWithinWindow;
    self.state = NSVisualEffectStateActive;
    self.wantsLayer = YES;
    self.layer.cornerRadius = 10;
    self.layer.borderWidth = 1;
    self.layer.borderColor = NSColor.separatorColor.CGColor;
    _rows = [NSStackView stackViewWithViews:@[]];
    _rows.orientation = NSUserInterfaceLayoutOrientationVertical;
    _rows.spacing = 0;
    _rows.edgeInsets = NSEdgeInsetsMake(5, 5, 5, 5);
    _rows.translatesAutoresizingMaskIntoConstraints = NO;
    [self addSubview:_rows];
    for (NSString *side in @[@"leadingAnchor", @"trailingAnchor", @"topAnchor", @"bottomAnchor"]) [[_rows valueForKey:side] constraintEqualToAnchor:[self valueForKey:side]].active = YES;
    self.hidden = YES;
    return self;
}
- (void)fill:(NSArray *)marks {
    for (NSView *old in _rows.arrangedSubviews.copy) [old removeFromSuperview];
    for (NSDictionary *one in marks) {
        TowerGuess *row = [[TowerGuess alloc] initWithMark:one];
        [_rows addArrangedSubview:row];
        [row.widthAnchor constraintEqualToAnchor:_rows.widthAnchor constant:-10].active = YES;
    }
    self.hidden = !marks.count;
}
- (void)light:(TowerGuess *)which {
    for (TowerGuess *row in _rows.arrangedSubviews) {
        row.on = row == which;
        row.needsDisplay = YES;
    }
}
- (NSString *)chosen {
    if (!self.hidden) for (TowerGuess *row in _rows.arrangedSubviews) if (row.on) return row.url;
    return nil;
}
- (BOOL)step:(int)way {
    NSArray<TowerGuess *> *rows = (id)_rows.arrangedSubviews;
    if (self.hidden || !rows.count) return NO;
    NSInteger at = [rows indexOfObjectPassingTest:^BOOL(TowerGuess *row, NSUInteger i, BOOL *stop) { return row.on; }];
    at = at == NSNotFound ? (way > 0 ? 0 : (NSInteger)rows.count - 1) : at + way;
    [self light:at >= 0 && at < (NSInteger)rows.count ? rows[at] : nil];
    return YES;
}
@end

@implementation TowerFind {
    NSTextField *_count;
    BOOL _landed;  // 已经停在某一处上了
}
- (instancetype)init {
    self = [super initWithFrame:NSZeroRect];
    self.material = NSVisualEffectMaterialMenu;
    self.blendingMode = NSVisualEffectBlendingModeWithinWindow;
    self.state = NSVisualEffectStateActive;
    self.wantsLayer = YES;
    self.layer.cornerRadius = 10;
    self.layer.borderWidth = 1;
    self.layer.borderColor = NSColor.separatorColor.CGColor;
    self.field = [NSTextField textFieldWithString:@""];
    self.field.placeholderString = self.field.accessibilityLabel = @"在网页里找";
    self.field.bezelStyle = NSTextFieldRoundedBezel;
    self.field.controlSize = NSControlSizeLarge;
    self.field.font = [NSFont systemFontOfSize:12.5];
    self.field.delegate = self;
    [self.field.widthAnchor constraintEqualToConstant:150].active = YES;
    _count = [NSTextField labelWithString:@""];
    _count.font = [NSFont monospacedDigitSystemFontOfSize:12 weight:NSFontWeightRegular];
    _count.textColor = NSColor.secondaryLabelColor;
    [_count.widthAnchor constraintGreaterThanOrEqualToConstant:44].active = YES;
    NSStackView *row = towerRow(@[self.field, _count, towerIconButton(@"chevron.up", @"上一处", self, @selector(before)), towerIconButton(@"chevron.down", @"下一处", self, @selector(after)), towerIconButton(@"xmark", @"关闭查找", self, @selector(shut))]);
    [self addSubview:row];
    [NSLayoutConstraint activateConstraints:@[[row.leadingAnchor constraintEqualToAnchor:self.leadingAnchor], [row.trailingAnchor constraintEqualToAnchor:self.trailingAnchor],
        [row.topAnchor constraintEqualToAnchor:self.topAnchor], [row.bottomAnchor constraintEqualToAnchor:self.bottomAnchor], [self.heightAnchor constraintEqualToConstant:40]]];
    self.hidden = YES;
    return self;
}
- (TowerChromiumView *)page { return towerWebs()[towerSide.now[@"current"]].view; }
- (void)open {
    self.hidden = NO;
    [self.window makeFirstResponder:self.field];
    [self.field selectText:nil];
    if (self.field.stringValue.length) [self look:YES next:NO];
}
- (void)look:(BOOL)forward next:(BOOL)next {
    if (!next) _landed = NO;
    if (!self.field.stringValue.length) {
        _count.stringValue = @"";
        return [self.page stopFind];
    }
    __weak TowerFind *me = self;
    self.page.found = ^(int count, int at) { [me found:count at:at]; };
    [self.page find:self.field.stringValue forward:forward next:next];
}
- (void)found:(int)count at:(int)at {
    if (self.hidden || !self.field.stringValue.length) return;
    // 刚找时内核只数个数，不停到第一处；催它一下
    if (count && !at) {
        if (!_landed) [self look:YES next:YES];
        _landed = YES;
        return;
    }
    _count.stringValue = count ? [NSString stringWithFormat:@"%d/%d", at, count] : @"没找到";
    if (towerQuiet) NSLog(@"Tower 网页里找: %@", _count.stringValue);
}
- (void)before { [self look:NO next:YES]; }
- (void)after { [self look:YES next:YES]; }
- (void)shut {
    if (self.hidden) return;
    self.hidden = YES;
    [self.page stopFind];
    [self.window makeFirstResponder:self.page];
}
- (void)controlTextDidChange:(NSNotification *)note { [self look:YES next:NO]; }
- (BOOL)control:(NSControl *)control textView:(NSTextView *)editor doCommandBySelector:(SEL)what {
    if (what == @selector(insertNewline:)) [self look:!(NSEvent.modifierFlags & NSEventModifierFlagShift) next:YES];
    else if (what == @selector(cancelOperation:)) [self shut];
    else return NO;
    return YES;
}
@end

static NSArray *marks;  // 面板还没建时先记着
NSArray *towerMarksNow(void) { return marks ?: @[]; }

void towerPanelMarks(const char *json) {
    NSArray *all = list(json);
    dispatch_async(dispatch_get_main_queue(), ^{
        marks = all;
        [towerSide fillMarks];
        if (towerQuiet) NSLog(@"Tower 书签栏: %@", [[all valueForKey:@"title"] componentsJoinedByString:@" "]);
    });
}

void towerPanelSuggest(const char *typed, const char *json) {
    NSString *was = @(typed);
    NSArray *all = list(json);
    dispatch_async(dispatch_get_main_queue(), ^{
        // 又打了别的字、或者已经离开地址栏，这份就过时了
        if (towerSide.address.currentEditor && [towerSide.address.stringValue isEqual:was]) [towerSide.suggest fill:all];
    });
}
