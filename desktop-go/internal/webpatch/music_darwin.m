// 小球跟着音乐动：只听名单里的音乐软件，只取音量一个数，声音不留、不存。小球露着才听；没放歌时每两秒看一眼谁在出声。
// 问声音系统一次要几十毫秒，都在 line 这条后台线上做，界面线程只管把音量告诉小球。
#import <AppKit/AppKit.h>
#import <CoreAudio/CoreAudio.h>
#import <CoreAudio/CATapDescription.h>
#import <CoreAudio/AudioHardwareTapping.h>
#import <libproc.h>
#include <stdatomic.h>
#include "_cgo_export.h"
#import "ball_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

static dispatch_queue_t line(void) {
    static dispatch_queue_t one;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ one = dispatch_queue_create("tower.music", dispatch_queue_attr_make_with_qos_class(DISPATCH_QUEUE_SERIAL, QOS_CLASS_UTILITY, 0)); });
    return one;
}

// 界面线程的
static NSTimer *scan, *meter;
static NSTimeInterval looked;
static BOOL running, wantMusic = YES;
// 后台线的
static NSArray<NSNumber *> *hearing;  // 正听着哪几个进程
static AudioObjectID tap, mixer;
static AudioDeviceIOProcID reader;
static int failures;
// 声音线程写，界面线程取：上次取走后最响的一下
static _Atomic float loudest;
static atomic_bool wanted;

static BOOL ask(AudioObjectID who, AudioObjectPropertySelector what, void *into, UInt32 size) {
    AudioObjectPropertyAddress at = {what, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
    return AudioObjectGetPropertyData(who, &at, 0, NULL, &size, into) == noErr;
}

static BOOL isMusic(NSString *bundle) { return bundle.length && towerIsMusicApp((char *)bundle.UTF8String); }

// 附属进程自己没名字，看它住在哪个程序里
static NSString *hostOf(pid_t pid) {
    NSString *own = [NSRunningApplication runningApplicationWithProcessIdentifier:pid].bundleIdentifier;
    if (own.length) return own;
    static NSMutableDictionary<NSString *, NSString *> *known;
    if (!known) known = [NSMutableDictionary new];
    char path[PROC_PIDPATHINFO_MAXSIZE];
    if (proc_pidpath(pid, path, sizeof path) <= 0) return nil;
    char *text = towerAppOf(path);
    NSString *app = @(text);
    free(text);
    if (!app.length) return nil;
    if (!known[app]) known[app] = [NSBundle bundleWithPath:app].bundleIdentifier ?: @"";
    return known[app];
}

static NSData *soundProcesses(void) {
    AudioObjectPropertyAddress at = {kAudioHardwarePropertyProcessObjectList, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
    UInt32 size = 0;
    if (AudioObjectGetPropertyDataSize(kAudioObjectSystemObject, &at, 0, NULL, &size) != noErr || !size) return nil;
    NSMutableData *raw = [NSMutableData dataWithLength:size];
    if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &at, 0, NULL, &size, raw.mutableBytes) != noErr) return nil;
    raw.length = size;
    return raw;
}

// 右侧网页的声音都从内核的附属进程出来，那是本程序直接起的；主界面和小球不算
bool towerWebSounding(void) {
    NSData *raw = soundProcesses();
    const AudioObjectID *all = raw.bytes;
    for (NSUInteger i = 0; i < raw.length / sizeof *all; i++) {
        UInt32 out = 0, in = 0;
        pid_t pid = 0;
        struct proc_bsdshortinfo who;
        ask(all[i], kAudioProcessPropertyIsRunningOutput, &out, sizeof out);
        ask(all[i], kAudioProcessPropertyIsRunningInput, &in, sizeof in);
        if ((out || in) && ask(all[i], kAudioProcessPropertyPID, &pid, sizeof pid) && pid > 0 &&
            proc_pidinfo(pid, PROC_PIDT_SHORTBSDINFO, 0, &who, sizeof who) == sizeof who && (pid_t)who.pbsi_ppid == getpid()) return true;
    }
    return false;
}

static NSArray<NSNumber *> *players(void) {
    NSData *raw = soundProcesses();
    const AudioObjectID *all = raw.bytes;
    NSMutableArray *found = [NSMutableArray new];
    for (NSUInteger i = 0; i < raw.length / sizeof *all; i++) {
        UInt32 sounding = 0;
        if (!ask(all[i], kAudioProcessPropertyIsRunningOutput, &sounding, sizeof sounding) || !sounding) continue;
        CFStringRef bundle = NULL;
        pid_t pid = 0;
        NSString *name = ask(all[i], kAudioProcessPropertyBundleID, &bundle, sizeof bundle) ? CFBridgingRelease(bundle) : nil;
        if (isMusic(name) || (ask(all[i], kAudioProcessPropertyPID, &pid, sizeof pid) && pid > 0 && isMusic(hostOf(pid)))) [found addObject:@(all[i])];
    }
    return [found sortedArrayUsingSelector:@selector(compare:)];
}

static void say(double level) {
    TowerBall *ball = towerBall;
    if (level > .01) towerNotesPulse(level);
    if (ball.ready) [ball.page evaluateJavaScript:[NSString stringWithFormat:@"window.__tnFloat&&__tnFloat.beat&&__tnFloat.beat(%.3f)", level] completionHandler:nil];
}

static void meterStop(void) {
    if (!meter) return;
    [meter invalidate];
    meter = nil;
    towerRhythmReset();
    say(0);
}

static void meterStart(void) {
    meterStop();
    if (!running) return;
    looked = NSProcessInfo.processInfo.systemUptime;
    meter = [NSTimer timerWithTimeInterval:.045 repeats:YES block:^(NSTimer *timer) {
        NSTimeInterval at = NSProcessInfo.processInfo.systemUptime;
        double level = towerRhythmFeed(atomic_exchange_explicit(&loudest, 0, memory_order_relaxed), at - looked);
        looked = at;
        if (level >= 0) say(level);
    }];
    meter.tolerance = .01;
    [NSRunLoop.mainRunLoop addTimer:meter forMode:NSRunLoopCommonModes];
}

static void deaf(void) {
    if (reader) {
        AudioDeviceStop(mixer, reader);
        AudioDeviceDestroyIOProcID(mixer, reader);
    }
    reader = NULL;
    if (mixer) AudioHardwareDestroyAggregateDevice(mixer);
    if (@available(macOS 14.2, *)) if (tap) AudioHardwareDestroyProcessTap(tap);
    mixer = tap = 0;
    hearing = nil;
    dispatch_async(dispatch_get_main_queue(), ^{ meterStop(); });
}

static const char *hear(NSArray<NSNumber *> *who) API_AVAILABLE(macos(14.2)) {
    CATapDescription *want = [[CATapDescription alloc] initStereoMixdownOfProcesses:who];
    want.name = @"Tower 小球听音量";
    want.privateTap = YES;
    want.muteBehavior = CATapUnmuted;
    if (AudioHardwareCreateProcessTap(want, &tap) != noErr || !tap) return "听不了";
    NSDictionary *device = @{@kAudioAggregateDeviceNameKey: @"Tower 小球听音量", @kAudioAggregateDeviceUIDKey: [@"tower.music." stringByAppendingString:NSUUID.UUID.UUIDString],
        @kAudioAggregateDeviceIsPrivateKey: @YES, @kAudioAggregateDeviceIsStackedKey: @NO, @kAudioAggregateDeviceTapAutoStartKey: @YES,
        @kAudioAggregateDeviceTapListKey: @[@{@kAudioSubTapUIDKey: want.UUID.UUIDString, @kAudioSubTapDriftCompensationKey: @YES}]};
    if (AudioHardwareCreateAggregateDevice((__bridge CFDictionaryRef)device, &mixer) != noErr || !mixer) return "建不了";
    OSStatus made = AudioDeviceCreateIOProcIDWithBlock(&reader, mixer, NULL, ^(const AudioTimeStamp *now, const AudioBufferList *in, const AudioTimeStamp *inAt, AudioBufferList *out, const AudioTimeStamp *outAt) {
        float most = 0;
        for (UInt32 i = 0; i < in->mNumberBuffers; i++) {
            const float *data = in->mBuffers[i].mData;
            UInt32 n = in->mBuffers[i].mDataByteSize / sizeof(float);
            float sum = 0;
            for (UInt32 k = 0; data && k < n; k++) sum += data[k] * data[k];
            if (n) most = fmaxf(most, sqrtf(sum / n));
        }
        if (most > atomic_load_explicit(&loudest, memory_order_relaxed)) atomic_store_explicit(&loudest, most, memory_order_relaxed);
    });
    if (made != noErr || !reader) return "读不了";
    return AudioDeviceStart(mixer, reader) == noErr ? NULL : "开不了";
}

static void look(void) {
    NSArray *now = atomic_load(&wanted) ? players() : @[];
    if ([now isEqual:hearing] || (!now.count && !hearing.count)) return;
    deaf();
    if (!now.count) return;
    const char *problem = "系统太旧";
    if (@available(macOS 14.2, *)) problem = hear(now);
    if (!problem) {
        failures = 0;
        hearing = now;
        dispatch_async(dispatch_get_main_queue(), ^{ meterStart(); });
        return;
    }
    NSLog(@"Tower 小球跟不了音乐: %s", problem);
    deaf();
    if (++failures < 3) return;
    dispatch_async(dispatch_get_main_queue(), ^{  // 别一直试；下次开关或重开再来
        [scan invalidate];
        scan = nil;
    });
}

void towerMusicRun(BOOL on) {
    on = on && wantMusic;
    if (on == running) return;
    running = on;
    atomic_store(&wanted, on);
    [scan invalidate];
    scan = nil;
    if (!on) {
        meterStop();
        towerNotesStop();
        dispatch_async(line(), ^{ deaf(); });
        return;
    }
    if (towerQuiet) return;  // 测试不听真的声音
    dispatch_async(line(), ^{
        failures = 0;
        look();
    });
    scan = [NSTimer scheduledTimerWithTimeInterval:2 repeats:YES block:^(NSTimer *timer) { dispatch_async(line(), ^{ look(); }); }];
    scan.tolerance = .5;
}

void towerSetMusic(bool on) {
    dispatch_async(dispatch_get_main_queue(), ^{
        wantMusic = on;
        if (!on) towerMusicRun(NO);
        [towerBall refresh];
    });
}

// 自动测试：假装放了两秒歌
void towerTestMusic(void) {
    __block int left = 44;
    [NSTimer scheduledTimerWithTimeInterval:.045 repeats:YES block:^(NSTimer *timer) {
        double level = towerRhythmFeed(left % 11 ? .2 : .4, .045);
        if (level >= 0 && running) say(level);
        if (--left <= 0) [timer invalidate];
    }];
}
