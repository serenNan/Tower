#import <AppKit/AppKit.h>
#include "include/cef_app.h"
#include "include/cef_application_mac.h"
#include "include/cef_client.h"
#include "include/wrapper/cef_library_loader.h"
#include <functional>
#include <filesystem>
#include <iostream>

@interface PilotApp : NSApplication <CefAppProtocol>
@property(nonatomic, getter=isHandlingSendEvent) BOOL handlingSendEvent;
@end
@implementation PilotApp
- (void)sendEvent:(NSEvent *)event {
    CefScopedSendingEvent sending;
    [super sendEvent:event];
}
@end

class Page final : public CefClient, public CefDisplayHandler, public CefLifeSpanHandler {
public:
    CefRefPtr<CefDisplayHandler> GetDisplayHandler() override { return this; }
    CefRefPtr<CefLifeSpanHandler> GetLifeSpanHandler() override { return this; }
    void OnTitleChange(CefRefPtr<CefBrowser>, const CefString& title) override {
        auto text = title.ToString();
        result = text;
    }
    void OnBeforeClose(CefRefPtr<CefBrowser>) override { closed = true; }
    std::string result;
    bool closed = false;
private:
    IMPLEMENT_REFCOUNTING(Page);
};

static bool Until(std::function<bool()> ready) {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:12];
    while (!ready() && deadline.timeIntervalSinceNow > 0) {
        @autoreleasepool {
            CefDoMessageLoopWork();
            NSDate *tick = [NSDate dateWithTimeIntervalSinceNow:0.005];
            NSEvent *event = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:tick
                                                  inMode:NSDefaultRunLoopMode dequeue:YES];
            if (event) [NSApp sendEvent:event];
        }
    }
    return ready();
}

class ProfileReady final : public CefRequestContextHandler {
public:
    void OnRequestContextInitialized(CefRefPtr<CefRequestContext>) override { ready = true; }
    bool ready = false;
private:
    IMPLEMENT_REFCOUNTING(ProfileReady);
};

static bool Visit(NSSplitView *split, NSView *panel, const std::string& profilePath,
                  const std::string& url, CGFloat divider) {
    CefRequestContextSettings settings;
    CefString(&settings.cache_path) = profilePath;
    CefRefPtr<ProfileReady> profile = new ProfileReady;
    auto context = CefRequestContext::CreateContext(settings, profile);
    if (!Until([&] { return profile->ready; })) return false;
    CefWindowInfo info;
    info.SetAsChild((__bridge void *)panel, CefRect(0, 0, panel.bounds.size.width, panel.bounds.size.height));
    CefRefPtr<Page> page = new Page;
    auto browser = CefBrowserHost::CreateBrowserSync(info, page, url, CefBrowserSettings(), nullptr, context);
    if (!browser) return false;
    auto host = browser->GetHost();
    bool embedded;
    @autoreleasepool {
        NSView *child = (__bridge NSView *)host->GetWindowHandle();
        child.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        [split setPosition:divider ofDividerAtIndex:0];
        [split layoutSubtreeIfNeeded];
        embedded = [child isDescendantOf:panel] && child.window == split.window &&
                        fabs(child.frame.size.width - panel.bounds.size.width) < 1;
    }
    bool loaded = Until([&] { return page->result.starts_with("received:"); });
    if (loaded) std::cout << page->result << std::endl;
    @autoreleasepool {
        NSView *child = (__bridge NSView *)host->GetWindowHandle();
        host->CloseBrowser(true);
        [child removeFromSuperview];
    }
    return Until([&] { return page->closed; }) && embedded && loaded;
}

static bool ShowDemo(NSWindow *window, NSSplitView *split, NSView *panel, bool check) {
    window.title = @"Tower Chromium 试用 · myMSC";
    window.releasedWhenClosed = NO;
    NSTextField *label = [NSTextField wrappingLabelWithString:@"Chromium 分栏试用\n\n右侧为 myMSC 官网。\n拖动分隔线可调整网页宽度。\n关闭窗口退出试用。"];
    label.frame = NSMakeRect(16, 400, 185, 160);
    [split.subviews.firstObject addSubview:label];
    [split setPosition:220 ofDividerAtIndex:0];
    [split layoutSubtreeIfNeeded];
    CefWindowInfo info;
    info.SetAsChild((__bridge void *)panel, CefRect(0, 0, panel.bounds.size.width, panel.bounds.size.height));
    CefRefPtr<Page> page = new Page;
    auto browser = CefBrowserHost::CreateBrowserSync(info, page, "https://www.mymsc.com/",
                                                    CefBrowserSettings(), nullptr, nullptr);
    if (!browser) return false;
    auto host = browser->GetHost();
    @autoreleasepool {
        NSView *child = (__bridge NSView *)host->GetWindowHandle();
        child.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    }
    bool success = true;
    if (check) {
        success = Until([&] { return page->result.find("Log in") != std::string::npos; });
        std::cout << page->result << std::endl;
    } else {
        [window center];
        [window makeKeyAndOrderFront:nil];
        while (window.visible) Until([&] { return !window.visible; });
    }
    @autoreleasepool {
        NSView *child = (__bridge NSView *)host->GetWindowHandle();
        host->CloseBrowser(true);
        [child removeFromSuperview];
    }
    return Until([&] { return page->closed; }) && success;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        bool check = argc == 2 && std::string(argv[1]) == "--check-demo";
        bool demo = argc == 1 || check || (argc == 2 && std::string(argv[1]).starts_with("-psn_"));
        if (!demo && argc != 4) return 2;
        CefScopedLibraryLoader loader;
        if (!loader.LoadInMain()) return 3;
        [PilotApp sharedApplication];
        [NSApp setActivationPolicy:demo && !check ? NSApplicationActivationPolicyRegular : NSApplicationActivationPolicyProhibited];
        CefSettings settings;
        NSString *directory = demo ? [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString]
                                   : [NSString stringWithUTF8String:argv[1]];
        if (demo && ![[NSFileManager defaultManager] createDirectoryAtPath:directory
                withIntermediateDirectories:NO attributes:nil error:nil]) return 2;
        auto root = std::filesystem::canonical(directory.fileSystemRepresentation).string();
        CefString(&settings.root_cache_path) = root;
        if (!CefInitialize(CefMainArgs(argc, argv), settings, nullptr, nullptr)) return 4;
        bool passed = true;
        @autoreleasepool {
            NSRect frame = NSMakeRect(0, 0, 900, 600);
            NSWindow *window = [[NSWindow alloc] initWithContentRect:frame styleMask:(NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable)
                                                             backing:NSBackingStoreBuffered defer:NO];
            NSSplitView *split = [[NSSplitView alloc] initWithFrame:frame];
            split.vertical = YES;
            NSView *panel = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 600, 600)];
            [split addSubview:[[NSView alloc] initWithFrame:NSMakeRect(0, 0, 300, 600)]];
            [split addSubview:panel];
            window.contentView = split;
            [split adjustSubviews];
            if (demo) passed = ShowDemo(window, split, panel, check);
            else for (std::string customer : {"alpha", "beta"}) {
                auto path = std::string(root) + "/" + customer;
                auto url = std::string(argv[2]) + "/" + (std::string(argv[3]) == "seed" ? customer : "read");
                passed = Visit(split, panel, path, url, customer == "alpha" ? 350 : 450) && passed;
            }
        }
        CefShutdown();
        if (demo) [[NSFileManager defaultManager] removeItemAtPath:directory error:nil];
        return passed ? 0 : 5;
    }
}
