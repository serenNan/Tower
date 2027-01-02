// 主窗口右侧的网页面板：标签条、地址栏、提示行、网页，和 AI 正在操作时底下那颗小条。
// 画什么由 internal/browser 的 Panel 定，点了什么走 towerBrowserPick。
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browserpanel_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

@implementation TowerSidePanel

- (instancetype)init {
    self = [super initWithFrame:NSZeroRect];
    self.wantsLayer = YES;
    self.tabs = [NSStackView stackViewWithViews:@[]];
    self.tabs.spacing = 2;
    self.tabs.translatesAutoresizingMaskIntoConstraints = NO;
    // 先一起缩窄，缩到头还放不下就横着滚
    NSScrollView *strip = [NSScrollView new];
    strip.drawsBackground = NO;
    strip.horizontalScrollElasticity = NSScrollElasticityNone;
    strip.verticalScrollElasticity = NSScrollElasticityNone;
    strip.documentView = self.tabs;
    [strip setContentHuggingPriority:1 forOrientation:NSLayoutConstraintOrientationHorizontal];
    NSLayoutConstraint *fit = [self.tabs.trailingAnchor constraintLessThanOrEqualToAnchor:strip.contentView.trailingAnchor];
    fit.priority = 500;
    [NSLayoutConstraint activateConstraints:@[fit, [strip.heightAnchor constraintEqualToConstant:30], [self.tabs.heightAnchor constraintEqualToConstant:30],
        [self.tabs.leadingAnchor constraintEqualToAnchor:strip.contentView.leadingAnchor], [self.tabs.topAnchor constraintEqualToAnchor:strip.contentView.topAnchor]]];
    self.full = towerIconButton(@"arrow.up.left.and.arrow.down.right", @"铺满窗口", self, @selector(fullOrBack));
    self.float_ = towerIconButton(@"macwindow.on.rectangle", @"把会话放进浮窗，边看网页边聊", self, @selector(floatSession));
    NSStackView *top = self.top = towerRow(@[strip, towerIconButton(@"plus", @"新标签", self, @selector(add)), self.float_, self.full, towerIconButton(@"sidebar.right", @"收起浏览器", self, @selector(hide))]);

    self.back = towerIconButton(@"chevron.left", @"后退", self, @selector(goBack));
    self.forward = towerIconButton(@"chevron.right", @"前进", self, @selector(goForward));
    self.reload = towerIconButton(@"arrow.clockwise", @"刷新", self, @selector(reloadOrStop));
    self.address = [NSTextField textFieldWithString:@""];
    self.address.accessibilityLabel = @"网址";
    self.address.placeholderString = @"搜索或输入网址";
    self.address.bezelStyle = NSTextFieldRoundedBezel;
    self.address.font = [NSFont systemFontOfSize:12.5];
    self.address.cell.scrollable = YES;
    self.address.delegate = self;
    self.address.target = self;
    self.address.action = @selector(go);
    ((NSTextFieldCell *)self.address.cell).sendsActionOnEndEditing = NO;
    [self.address setContentHuggingPriority:1 forOrientation:NSLayoutConstraintOrientationHorizontal];
    [self.address setContentCompressionResistancePriority:1 forOrientation:NSLayoutConstraintOrientationHorizontal];
    self.address.controlSize = NSControlSizeLarge;
    self.company = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO];
    self.company.bezelStyle = NSBezelStyleAccessoryBarAction;
    self.company.font = [NSFont systemFontOfSize:12];
    self.company.toolTip = @"公司登录空间：每家公司各登各的，互不影响";
    self.company.target = self;
    self.company.action = @selector(pickCompany);
    self.company.accessibilityLabel = @"公司登录空间";
    ((NSPopUpButtonCell *)self.company.cell).lineBreakMode = NSLineBreakByTruncatingTail;
    [self.company.heightAnchor constraintEqualToConstant:30].active = YES;
    [self.company.widthAnchor constraintLessThanOrEqualToConstant:120].active = YES;
    [self.company setContentCompressionResistancePriority:300 forOrientation:NSLayoutConstraintOrientationHorizontal];
    self.more = towerIconButton(@"ellipsis.circle", @"更多", self, @selector(showMore));
    NSStackView *bar = towerRow(@[self.back, self.forward, self.reload, self.address, self.company, self.more]);

    self.notice = [NSTextField labelWithString:@""];
    self.notice.font = [NSFont systemFontOfSize:12];
    self.notice.lineBreakMode = NSLineBreakByTruncatingTail;
    [self.notice setContentHuggingPriority:1 forOrientation:NSLayoutConstraintOrientationHorizontal];
    [self.notice setContentCompressionResistancePriority:1 forOrientation:NSLayoutConstraintOrientationHorizontal];
    self.yes = [NSButton buttonWithTitle:@"" target:self action:@selector(sayYes)];
    self.yes.bezelColor = NSColor.controlAccentColor;
    NSButton *no = self.no = [NSButton buttonWithTitle:@"不用" target:self action:@selector(sayNo)];
    no.controlSize = self.yes.controlSize = NSControlSizeLarge;
    NSStackView *notice = towerRow(@[self.notice, no, self.yes]);
    notice.spacing = 8;
    self.noticeRow = notice;

    self.page = [NSView new];
    self.page.clipsToBounds = YES;
    TowerGrip *grip = self.grip = [TowerGrip new];
    NSView *marks = self.marks = [TowerMarks new];
    for (NSView *v in @[top, bar, marks, notice, self.page, grip]) {
        v.translatesAutoresizingMaskIntoConstraints = NO;
        [self addSubview:v];
    }
    [self buildOver];
    NSBox *line = [NSBox new];
    line.boxType = NSBoxSeparator;
    line.translatesAutoresizingMaskIntoConstraints = NO;
    [self addSubview:line];
    [self buildDrops];
    self.marksHeight = [marks.heightAnchor constraintEqualToConstant:0];
    self.noticeHeight = [notice.heightAnchor constraintEqualToConstant:0];
    NSMutableArray *all = [NSMutableArray arrayWithArray:@[
        [top.topAnchor constraintEqualToAnchor:self.topAnchor], [top.heightAnchor constraintEqualToConstant:RowHeight],
        [bar.topAnchor constraintEqualToAnchor:top.bottomAnchor], [bar.heightAnchor constraintEqualToConstant:RowHeight],
        [marks.topAnchor constraintEqualToAnchor:bar.bottomAnchor], self.marksHeight,
        [notice.topAnchor constraintEqualToAnchor:marks.bottomAnchor], self.noticeHeight,
        [self.page.topAnchor constraintEqualToAnchor:notice.bottomAnchor], [self.page.bottomAnchor constraintEqualToAnchor:self.bottomAnchor],
        [line.topAnchor constraintEqualToAnchor:self.page.topAnchor], [line.leadingAnchor constraintEqualToAnchor:self.page.leadingAnchor], [line.trailingAnchor constraintEqualToAnchor:self.page.trailingAnchor],
        [grip.leadingAnchor constraintEqualToAnchor:self.leadingAnchor], [grip.widthAnchor constraintEqualToConstant:6],
        [grip.topAnchor constraintEqualToAnchor:self.topAnchor], [grip.bottomAnchor constraintEqualToAnchor:self.bottomAnchor]]];
    for (NSView *v in @[top, bar, marks, notice, self.page]) {
        [all addObject:[v.leadingAnchor constraintEqualToAnchor:self.leadingAnchor constant:v == self.page ? 1 : 0]];
        [all addObject:[v.trailingAnchor constraintEqualToAnchor:self.trailingAnchor]];
    }
    [NSLayoutConstraint activateConstraints:all];
    [self fillMarks];
    return self;
}

// 盖在网页上的两样：打不开时的说明，AI 正在操作时底下的小条
- (void)buildOver {
    self.hint = [NSTextField wrappingLabelWithString:@""];
    self.hint.alignment = NSTextAlignmentCenter;
    self.hint.textColor = NSColor.secondaryLabelColor;
    self.again = [NSButton buttonWithTitle:@"重试" target:self action:@selector(retry)];
    self.again.controlSize = NSControlSizeLarge;
    self.risk = [NSButton buttonWithTitle:@"不安全，仍要打开" target:self action:@selector(openAnyway)];
    self.risk.controlSize = NSControlSizeLarge;
    NSStackView *lost = [NSStackView stackViewWithViews:@[self.hint, self.again, self.risk]];
    lost.orientation = NSUserInterfaceLayoutOrientationVertical;
    lost.spacing = 12;
    self.lost = lost;

    self.doing = [NSTextField labelWithString:@""];
    self.doing.font = [NSFont systemFontOfSize:12];
    NSImageView *dot = [NSImageView imageViewWithImage:[NSImage imageWithSystemSymbolName:@"cursorarrow.rays" accessibilityDescription:nil]];
    dot.contentTintColor = NSColor.controlAccentColor;
    NSButton *stop = [NSButton buttonWithTitle:@"停用" target:self action:@selector(toggleAgent)];
    stop.controlSize = NSControlSizeLarge;
    stop.toolTip = @"收回控制，这个会话的 AI 不能再操作网页";
    NSStackView *inside = towerRow(@[dot, self.doing, stop]);
    inside.spacing = 6;
    NSVisualEffectView *pill = [NSVisualEffectView new];
    pill.material = NSVisualEffectMaterialHUDWindow;
    pill.blendingMode = NSVisualEffectBlendingModeWithinWindow;
    pill.state = NSVisualEffectStateActive;
    pill.wantsLayer = YES;
    pill.layer.cornerRadius = 20;
    pill.layer.masksToBounds = YES;
    [pill addSubview:inside];
    self.pill = pill;
    for (NSView *v in @[lost, pill]) {
        v.translatesAutoresizingMaskIntoConstraints = NO;
        v.hidden = YES;
        [self addSubview:v];
        [v.centerXAnchor constraintEqualToAnchor:self.page.centerXAnchor].active = YES;
        [v.widthAnchor constraintLessThanOrEqualToAnchor:self.page.widthAnchor constant:-40].active = YES;
    }
    [NSLayoutConstraint activateConstraints:@[
        [lost.centerYAnchor constraintEqualToAnchor:self.page.centerYAnchor constant:-40], [pill.bottomAnchor constraintEqualToAnchor:self.page.bottomAnchor constant:-16],
        [pill.heightAnchor constraintEqualToConstant:40], [inside.leadingAnchor constraintEqualToAnchor:pill.leadingAnchor constant:4], [inside.trailingAnchor constraintEqualToAnchor:pill.trailingAnchor constant:-2],
        [inside.topAnchor constraintEqualToAnchor:pill.topAnchor], [inside.bottomAnchor constraintEqualToAnchor:pill.bottomAnchor]]];
}

// 压在网页上面的联想和查找
- (void)buildDrops {
    self.suggest = [TowerSuggest new];
    self.find = [TowerFind new];
    for (NSView *v in @[self.find, self.suggest]) {
        v.translatesAutoresizingMaskIntoConstraints = NO;
        [self addSubview:v];
    }
    NSLayoutConstraint *wide = [self.suggest.widthAnchor constraintEqualToConstant:460];
    wide.priority = 600;
    [NSLayoutConstraint activateConstraints:@[wide, [self.suggest.leadingAnchor constraintEqualToAnchor:self.leadingAnchor constant:8], [self.suggest.trailingAnchor constraintLessThanOrEqualToAnchor:self.trailingAnchor constant:-8],
        [self.suggest.topAnchor constraintEqualToAnchor:self.address.bottomAnchor constant:6], [self.find.topAnchor constraintEqualToAnchor:self.page.topAnchor constant:8], [self.find.trailingAnchor constraintEqualToAnchor:self.trailingAnchor constant:-12]]];
}

- (void)fillMarks {
    NSArray *all = towerMarksNow();
    self.marksHeight.constant = all.count ? MarksHeight : 0;
    self.marks.hidden = !all.count;
    [self.marks fill:all];
}

- (BOOL)wantsUpdateLayer { return YES; }
- (void)updateLayer { self.layer.backgroundColor = (self.paper ?: NSColor.windowBackgroundColor).CGColor; }
- (void)mouseDown:(NSEvent *)event {  // 顶上空白处能拖窗口
    if ([self convertPoint:event.locationInWindow fromView:nil].y > self.bounds.size.height - RowHeight) [self.window performWindowDragWithEvent:event];
}

- (void)drawTabs {
    NSArray *want = self.now[@"tabs"];
    NSArray<TowerTab *> *have = (id)self.tabs.arrangedSubviews;
    if (![[have valueForKey:@"number"] isEqual:[want valueForKey:@"id"]]) {
        for (NSView *v in have) [v removeFromSuperview];
        for (NSDictionary *one in want) [self.tabs addArrangedSubview:[[TowerTab alloc] initWithNumber:[one[@"id"] intValue]]];
        have = (id)self.tabs.arrangedSubviews;
        for (NSUInteger i = 1; i < have.count; i++) [have[i].widthAnchor constraintEqualToAnchor:have[0].widthAnchor].active = YES;
    }
    [have enumerateObjectsUsingBlock:^(TowerTab *tab, NSUInteger i, BOOL *stop) {
        tab.name.stringValue = tab.toolTip = want[i][@"title"];
        tab.current = [want[i][@"id"] isEqual:self.now[@"current"]];
        tab.needsDisplay = YES;
        if (tab.current && self.shown != tab.number) {
            [self layoutSubtreeIfNeeded];
            [tab scrollRectToVisible:tab.bounds];
        }
    }];
}

- (void)drawCompanies {
    NSArray *names = [self.now[@"companies"] isKindOfClass:NSArray.class] ? self.now[@"companies"] : @[];
    NSString *mine = self.now[@"company"];
    if (mine.length && ![names containsObject:mine]) names = [names arrayByAddingObject:mine];
    NSArray *titles = [@[@"不分公司"] arrayByAddingObjectsFromArray:names];
    if (![self.company.itemTitles isEqual:titles]) {
        [self.company removeAllItems];
        [self.company addItemsWithTitles:titles];
    }
    [self.company selectItemAtIndex:mine.length ? [titles indexOfObject:mine] : 0];
    self.company.hidden = !names.count;
}

- (void)draw {
    [self drawTabs];
    [self drawCompanies];
    NSString *address = self.now[@"address"], *problem = self.now[@"error"], *notice = self.now[@"notice"];
    BOOL loading = [self.now[@"loading"] boolValue], empty = !address.length;
    // 正在输入时不动它；换了标签就得换
    BOOL typing = self.address.currentEditor != nil, moved = self.shown != [self.now[@"current"] intValue];
    self.shown = [self.now[@"current"] intValue];
    if (typing && moved) [self.address abortEditing];
    if (!typing || moved) self.address.stringValue = address;
    if (typing && moved && empty) [self editAddress];
    self.back.enabled = [self.now[@"back"] boolValue];
    self.forward.enabled = [self.now[@"forward"] boolValue];
    self.reload.enabled = !empty;
    self.reload.image = [NSImage imageWithSystemSymbolName:loading ? @"xmark" : @"arrow.clockwise" accessibilityDescription:loading ? @"停止" : @"刷新"];
    self.reload.toolTip = loading ? @"停止" : @"刷新";
    self.noticeRow.hidden = !notice.length;
    self.noticeHeight.constant = notice.length ? NoticeHeight : 0;
    self.notice.stringValue = self.notice.toolTip = notice;
    self.yes.title = self.now[@"yes"];
    self.yes.hidden = ![self.now[@"yes"] length];
    self.no.title = self.now[@"no"];
    self.no.hidden = ![self.now[@"no"] length];
    BOOL full = [self.now[@"full"] boolValue];
    self.full.image = [NSImage imageWithSystemSymbolName:full ? @"arrow.down.right.and.arrow.up.left" : @"arrow.up.left.and.arrow.down.right" accessibilityDescription:full ? @"退出铺满" : @"铺满窗口"];
    self.full.toolTip = full ? @"退出铺满（Esc）" : @"铺满窗口";
    self.float_.hidden = !full;
    self.grip.hidden = full;
    self.risk.hidden = !problem.length || !towerWebs()[self.now[@"current"]].risky;
    if (moved) self.find.hidden = YES;
    self.hint.stringValue = problem.length ? [@"网页打不开\n" stringByAppendingString:problem] : @"在上面输入网址或要搜的内容";
    self.again.hidden = !problem.length;
    self.lost.hidden = !problem.length && !empty;
    self.doing.stringValue = [@"会话 AI：" stringByAppendingString:[self.now[@"doing"] length] ? self.now[@"doing"] : @"正在用网页"];
    self.pill.hidden = ![self.now[@"agent"] isEqual:@"active"];

    NSView *view = towerWebs()[self.now[@"current"]].view;
    for (NSView *old in self.page.subviews.copy) if (old != view) [old removeFromSuperview];
    if (view && view.superview != self.page && !towerTheaterHolds(view)) {
        view.frame = self.page.bounds;
        view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        [self.page addSubview:view];
    }
    view.hidden = !self.lost.hidden;  // 空网页是白的，会衬得说明看不清
}
@end
