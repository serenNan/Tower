"""在语音专用 Python 环境中运行：装好模型后，每收到一行录音路径就回一行转写结果，没有人声回空；路径后面用制表符隔开的是提示词；空行表示用户又开口了，重新计时；空闲一阵自己退出，不长占内存。"""
import contextlib
import io
import json
import re
import select
import sys
import wave
from pathlib import Path


IDLE_S = 30      # 认完一句后没人再开口，等多久退出
SPEAK_S = 65     # 用户开口后等录音送来，要长过网页一句最长的 60 秒


def _voice_config(model):
    import sherpa_onnx
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model, config.silero_vad.threshold, config.sample_rate = str(model), 0.5, 16000
    return config


def _spoken(samples, config, need=0.25):
    """人声累计够不够 need 秒；敲键盘、关门、音乐不算。"""
    import sherpa_onnx
    detector, heard = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60), 0
    for start in range(0, len(samples)-511, 512):
        detector.accept_waveform(samples[start:start+512])
        heard += detector.is_speech_detected()
        if heard*512/16000 >= need:
            return True
    return False


def _streaming(model):
    import numpy as np
    import sherpa_onnx
    recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(model/'tokens.txt'), encoder=str(model/'encoder.int8.onnx'),
        decoder=str(model/'decoder.onnx'), joiner=str(model/'joiner.int8.onnx'))

    def recognize(samples, names):
        stream = recognizer.create_stream()
        for start in range(0, len(samples), 16000):
            stream.accept_waveform(16000, samples[start:start+16000])
            while recognizer.is_ready(stream):
                recognizer.decode_stream(stream)
        stream.accept_waveform(16000, np.zeros(24000, dtype=np.float32))
        stream.input_finished()
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        return recognizer.get_result(stream)
    return recognize


def _whole(model):
    import sherpa_onnx
    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(model/'model.int8.onnx'), tokens=str(model/'tokens.txt'), language='zh', use_itn=True)

    def recognize(samples, names):
        stream = recognizer.create_stream()
        stream.accept_waveform(16000, samples)
        recognizer.decode_stream(stream)
        return stream.result.text
    return recognize


def _bare(text):
    return re.sub(r'\W', '', text).lower()


def recited(text, names):
    """没听到话时千问会把提示词照着背出来：连着三个都对上就是在背。"""
    return any(_bare(''.join(names[at:at+3])) in _bare(text) for at in range(len(names)-2))


def looping(text):
    """一段话来回念三遍以上：多半跑飞了；用户也可能真这么说，所以只重听，不直接扔。"""
    return bool(re.search(r'(.{4,40}?)\1{2}', _bare(text)))


def crammed(text, seconds):
    """字多得这么短的时间里说不完：肯定不是用户说的。"""
    return len(re.findall(r'[\u4e00-\u9fff]|[a-z0-9]+', text.lower())) > 10*seconds+10


def careful(hear, samples, names):
    """千问没听到话会背提示词，偶尔跑飞来回念：看着不对就去掉提示词重听一遍，还不对当没听清。"""
    text, seconds = hear(samples, names), len(samples)/16000
    if recited(text, names) or looping(text) or crammed(text, seconds):
        text = hear(samples, None)
        text = '' if crammed(text, seconds) else text
    return text.strip()


def hint(names):
    return '可能提到的词：'+'、'.join(names)+'。' if names else None


def _qwen(model):
    import mlx.core as mx
    import numpy as np
    import zhconv
    from mlx_audio.stt import load
    mx.set_cache_limit(64*2**20)                     # 算完的临时内存不攒着
    with contextlib.redirect_stdout(sys.stderr):     # 回结果的那条线上不能混进别的字
        engine = load(str(model))

    def hear(samples, names):
        with contextlib.redirect_stdout(sys.stderr):
            return engine.generate(samples, language='Chinese', temperature=0.0, max_tokens=60+len(samples)//1300,
                                   system_prompt=hint(names)).text
    hear(np.zeros(16000, dtype=np.float32), None)    # 头一次要多花点时间，趁用户还在说先跑掉

    def recognize(samples, names):
        text = careful(hear, samples, names)
        mx.clear_cache()
        return zhconv.convert(text, 'zh-hans')      # 偶尔会冒出繁体
    return recognize


def packed(samples):
    """16k 单声道的 wav，放在内存里。"""
    out = io.BytesIO()
    with wave.open(out, 'wb') as clip:
        clip.setparams((1, 2, 16000, 0, 'NONE', ''))
        clip.writeframes(samples.tobytes())
    return out.getvalue()


def _samples(path):
    import numpy as np
    with wave.open(path, 'rb') as source:
        return np.frombuffer(source.readframes(source.getnframes()), dtype='<i2').astype(np.float32) / 32768


def main(model, vad):
    recognize = (_qwen if (model/'model.safetensors').is_file() else _whole if (model/'model.int8.onnx').is_file() else _streaming)(model)
    config = _voice_config(vad) if vad.is_file() else None          # 没装人声模型就不拦，由调用方标成没把握
    lines, wait = sys.stdin.buffer.raw, SPEAK_S     # 不经缓冲读：两行挤在一起到时，剩下那行 select 才看得见
    while select.select([lines], [], [], wait)[0]:
        line = lines.readline()
        if not line:
            return
        (path, *names), wait = line.decode().strip().split('\t'), SPEAK_S
        if not path:
            continue
        samples = _samples(path)
        print(json.dumps(recognize(samples, names) if config is None or _spoken(samples, config) else ''), flush=True)
        wait = IDLE_S


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]))
