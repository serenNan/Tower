// 会话 AI 用网页时要的两样：在独立环境里跑脚本，截图。
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browser_darwin.h"

static char *text(NSString *s) { return (char *)(s ?: @"").UTF8String; }

// 用着时网页照常运转、当自己有焦点；十几秒没再用就撤掉，没人看的网页跟着歇下
static void wake(TowerWeb *web) {
    NSUInteger turn = ++web.used;
    if (!web.view.superview) towerWebPark(web.view);
    if (turn == 1) [web.view agentCommand:@"Emulation.setFocusEmulationEnabled" arguments:@{@"enabled": @YES} completion:^(id value, NSString *error) {}];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 15 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (web.used != turn) return;
        web.used = 0;
        [web.view agentCommand:@"Emulation.setFocusEmulationEnabled" arguments:@{@"enabled": @NO} completion:^(id value, NSString *error) {}];
        if (!towerWebShown(web.view)) [web.view removeFromSuperview];
    });
}

// AI 的脚本单独一个环境，网页自己的脚本看不到
static void inWorld(TowerWeb *web, void (^then)(NSNumber *world, NSString *error)) {
    if (web.world) return then(web.world, nil);
    [web.view agentCommand:@"Page.getFrameTree" arguments:@{} completion:^(NSDictionary *tree, NSString *error) {
        NSString *frame = tree[@"frameTree"][@"frame"][@"id"];
        if (!frame) return then(nil, error ?: @"网页还没准备好");
        [web.view agentCommand:@"Page.createIsolatedWorld" arguments:@{@"frameId": frame, @"worldName": @"TowerAgent"} completion:^(NSDictionary *made, NSString *error) {
            web.world = made[@"executionContextId"];
            then(web.world, web.world ? nil : error ?: @"网页还没准备好");
        }];
    }];
}

static void run(TowerWeb *web, NSString *function, NSDictionary *arguments, int left, void (^then)(NSString *said, NSString *error)) {
    inWorld(web, ^(NSNumber *world, NSString *error) {
        if (!world) return then(nil, error);
        [web.view agentCommand:@"Runtime.callFunctionOn" arguments:@{@"functionDeclaration": function, @"executionContextId": world, @"arguments": @[@{@"value": arguments}],
                                                                      @"awaitPromise": @YES, @"returnByValue": @YES, @"userGesture": @YES} completion:^(NSDictionary *said, NSString *error) {
            // 刚好换了页，手里这个环境已经没了
            if (left && [error containsString:@"Cannot find context"]) {
                if ([web.world isEqual:world]) web.world = nil;
                return run(web, function, arguments, left - 1, then);
            }
            id value = said[@"result"][@"value"];
            then([value isKindOfClass:NSString.class] ? value : nil, error);
        }];
    });
}

// 封闭的组件脚本自己看不进去，漏了里面的密码框就遮不住：从内核那边找到，登记给脚本环境
static void closedRoots(NSDictionary *node, NSMutableArray *found) {
    for (NSDictionary *root in node[@"shadowRoots"]) if ([root[@"shadowRootType"] isEqual:@"closed"]) [found addObject:root[@"backendNodeId"]];
    for (NSString *part in @[@"children", @"shadowRoots"]) for (NSDictionary *one in node[part]) closedRoots(one, found);
    if (node[@"contentDocument"]) closedRoots(node[@"contentDocument"], found);
}

static void openRoots(TowerWeb *web, BOOL surely, void (^then)(NSString *error)) {
    // 通篇找一遍不便宜：平时有没认过的自定义组件才找，截图前一定找
    NSString *fresh = @"async function(){const seen=globalThis.towerSeen||(globalThis.towerSeen=new WeakSet);let n=0;const look=r=>{for(const e of r.querySelectorAll('*')){if(e.shadowRoot)look(e.shadowRoot);else if(e.localName.includes('-')&&!seen.has(e)){seen.add(e);n++}}};look(document);return ''+n}";
    run(web, fresh, @{}, 1, ^(NSString *said, NSString *error) {
        if (error || (!surely && !said.intValue)) return then(error);
        NSNumber *world = web.world;
        [web.view agentCommand:@"DOM.getDocument" arguments:@{@"depth": @-1, @"pierce": @YES} completion:^(NSDictionary *tree, NSString *error) {
            NSMutableArray *found = [NSMutableArray new];
            if (tree[@"root"]) closedRoots(tree[@"root"], found);
            if (error || !world || !found.count) return then(error);
            dispatch_group_t all = dispatch_group_create();
            __block NSString *problem;
            for (NSNumber *node in found) {
                dispatch_group_enter(all);
                [web.view agentCommand:@"DOM.resolveNode" arguments:@{@"backendNodeId": node, @"executionContextId": world, @"objectGroup": @"tower"} completion:^(NSDictionary *got, NSString *error) {
                    NSString *object = got[@"object"][@"objectId"];
                    if (!object) { problem = error; return dispatch_group_leave(all); }
                    [web.view agentCommand:@"Runtime.callFunctionOn" arguments:@{@"objectId": object, @"functionDeclaration": @"function(){(globalThis.towerShades||(globalThis.towerShades=new WeakMap)).set(this.host,this)}"}
                                completion:^(id value, NSString *error) { problem = problem ?: error; dispatch_group_leave(all); }];
                }];
            }
            dispatch_group_notify(all, dispatch_get_main_queue(), ^{ then(surely ? problem : nil); });
        }];
    });
}

void towerWebRun(int number, int ticket, const char *script, const char *json) {
    NSString *body = @(script);
    NSDictionary *arguments = [NSJSONSerialization JSONObjectWithData:[@(json) dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    if (![arguments isKindOfClass:NSDictionary.class]) arguments = @{};
    dispatch_async(dispatch_get_main_queue(), ^{
        TowerWeb *web = towerWebs()[@(number)];
        if (!web.view) return towerWebAnswer(ticket, "", "网页已经关了");
        if (!arguments[@"quiet"]) wake(web);  // 只看一眼的，不叫醒它
        NSString *names = [arguments.allKeys componentsJoinedByString:@","];
        NSString *function = [NSString stringWithFormat:@"async function(__a){const {%@}=__a;const __r=await(async()=>{%@\n})();return JSON.stringify(__r) ?? 'null'}", names, body];
        void (^start)(NSString *) = ^(NSString *problem) {
            if (problem) return towerWebAnswer(ticket, "", text(problem));
            run(web, function, arguments, 1, ^(NSString *said, NSString *error) { towerWebAnswer(ticket, text(said), error ? text(error.length ? error : @"没跑成") : ""); });
        };
        NSString *what = arguments[@"name"];
        if ([what isEqual:@"veil"]) openRoots(web, YES, start);
        else if ([what isEqual:@"snapshot"]) openRoots(web, NO, start);
        else start(nil);
    });
}

// 图按网页坐标的尺寸存，图上的像素就是点击用的 x、y
static NSString *savePicture(NSData *data, NSSize size, NSString *path) {
    NSImage *image = data ? [[NSImage alloc] initWithData:data] : nil;
    if (!image || size.width < 1 || size.height < 1) return @"没拍成";
    NSBitmapImageRep *map = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:size.width pixelsHigh:size.height bitsPerSample:8 samplesPerPixel:4
                                                                      hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:map];
    [NSColor.whiteColor setFill];
    NSRectFill((NSRect){NSZeroPoint, size});
    [image drawInRect:(NSRect){NSZeroPoint, size}];
    [NSGraphicsContext restoreGraphicsState];
    NSData *jpeg = [map representationUsingType:NSBitmapImageFileTypeJPEG properties:@{NSImageCompressionFactor: @.75}];
    BOOL ok = jpeg && [NSFileManager.defaultManager createFileAtPath:path contents:jpeg attributes:@{NSFilePosixPermissions: @0600}];
    return ok ? nil : @"图片没存下";
}

void towerWebShot(int number, int ticket, const char *path) {
    NSString *where = @(path);
    dispatch_async(dispatch_get_main_queue(), ^{
        TowerWeb *web = towerWebs()[@(number)];
        if (!web.view) return towerWebAnswer(ticket, "", "网页已经关了");
        wake(web);
        [web.view agentCommand:@"Page.captureScreenshot" arguments:@{@"format": @"jpeg", @"quality": @85} completion:^(NSDictionary *shot, NSString *error) {
            if (!shot[@"data"]) return towerWebAnswer(ticket, "", text(error ?: @"没拍成"));
            // 网页可能放大缩小过，尺寸问网页自己
            run(web, @"async function(){return innerWidth+','+innerHeight}", @{}, 1, ^(NSString *said, NSString *error) {
                NSArray *side = [said componentsSeparatedByString:@","];
                NSSize size = side.count == 2 ? NSMakeSize([side[0] intValue], [side[1] intValue]) : NSZeroSize;
                NSString *why = savePicture([[NSData alloc] initWithBase64EncodedString:shot[@"data"] options:0], size, where);
                towerWebAnswer(ticket, text([NSString stringWithFormat:@"[%.0f,%.0f]", size.width, size.height]), text(why));
            });
        }];
    });
}
