#include <stdbool.h>
#include "sherpa-onnx/c-api/c-api.h"

#ifdef __cplusplus
extern "C" {
#endif
// 会抛异常的几步走这里，见 SherpaSafe.mm
const SherpaOnnxOfflineRecognizer *EarMakeRecognizer(const SherpaOnnxOfflineRecognizerConfig *config);
const SherpaOnnxVoiceActivityDetector *EarMakeDetector(const SherpaOnnxVadModelConfig *config, float seconds);
bool EarDecode(const SherpaOnnxOfflineRecognizer *recognizer, const SherpaOnnxOfflineStream *stream);
bool EarFeed(const SherpaOnnxVoiceActivityDetector *detector, const float *sound, int32_t count);
#ifdef __cplusplus
}
#endif
