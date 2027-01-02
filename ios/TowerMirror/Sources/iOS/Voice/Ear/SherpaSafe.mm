#import "Sherpa-Bridging.h"
#include <exception>
#include <os/log.h>

// 库里出错会抛 C++ 异常，Swift 接不住，整个 App 就闪退；在这里接住，当没听成。原因只有模型内部的层名和尺寸，没有用户说的话。
static void note(const char *step, const char *why) {
    static os_log_t log = os_log_create("com.serennan.towermirror", "voice");
    os_log_error(log, "手机模型出错 %{public}s：%{public}.300s", step, why);
}
const SherpaOnnxOfflineRecognizer *EarMakeRecognizer(const SherpaOnnxOfflineRecognizerConfig *config) {
    try { return SherpaOnnxCreateOfflineRecognizer(config); } catch (const std::exception &error) { note("建识别器", error.what()); } catch (...) { note("建识别器", "说不清"); }
    return nullptr;
}

const SherpaOnnxVoiceActivityDetector *EarMakeDetector(const SherpaOnnxVadModelConfig *config, float seconds) {
    try { return SherpaOnnxCreateVoiceActivityDetector(config, seconds); } catch (const std::exception &error) { note("建人声检测", error.what()); } catch (...) { note("建人声检测", "说不清"); }
    return nullptr;
}

bool EarDecode(const SherpaOnnxOfflineRecognizer *recognizer, const SherpaOnnxOfflineStream *stream) {
    try { SherpaOnnxDecodeOfflineStream(recognizer, stream); return true; } catch (const std::exception &error) { note("识别", error.what()); } catch (...) { note("识别", "说不清"); }
    return false;
}

bool EarFeed(const SherpaOnnxVoiceActivityDetector *detector, const float *sound, int32_t count) {
    try { SherpaOnnxVoiceActivityDetectorAcceptWaveform(detector, sound, count); return true; } catch (const std::exception &error) { note("判人声", error.what()); } catch (...) { note("判人声", "说不清"); }
    return false;
}
