"""离线听写：配了 Windows 就先交给它听，不行再用本机；先判断有没有人声，录音和文字都不落日志。"""
import io
import json
import os
import select
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

from . import ROOT, log, operation, voice_hear as windows

MAX_AUDIO_BYTES = 10 * 1024 * 1024
ASR_MODELS = Path('Library/Application Support/clawd-on-desk/voice-models')
# 按顺序用第一个装着的：前者整句一次识别，更快也更准
ASR_NAMES = ('sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09',
             'sherpa-onnx-x-asr-160ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05')
# 装了千问就先用它：自带环境，错字少一半以上，还能照着会话名和常用词听；没装、坏了就用上面的
QWEN = Path('Library/Application Support/Tower/voice-asr')
QWEN_MODEL = 'qwen3-asr-0.6b-8bit'
SICK_S = 600                    # 千问起不来或卡死了，这么久内不再试它
_sick = float('-inf')           # 上次出毛病是几时
WAIT_S = 27                     # 等上一段识别让出来的时间，要长过短句卡住后放弃的时间
_ASR_LOCK = threading.Lock()
_START_LOCK = threading.Lock()
_worker = None                  # 装好模型的识别进程：（启动参数, 进程）；认完一句 30 秒没人再开口就自己退出
WORKER = Path(__file__).with_name('voice_sherpa.py')


def _audio_command(engine, args, timeout, **options):
    start = time.monotonic()
    code = -1
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout, **options)
        code = result.returncode
        return result.stdout if not code else None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        log(f'{engine} {time.monotonic()-start:.2f}s', code)


def _commands():
    """（按先后试的识别进程启动参数, 人声模型路径）；什么都没装就是空的。"""
    folder, qwen, found = Path.home()/ASR_MODELS, Path.home()/QWEN, []
    chosen = os.getenv('TOWER_VOICE_ASR_MODEL')
    model = Path(chosen).expanduser() if chosen else next((folder/name for name in ASR_NAMES if (folder/name).is_dir()), folder/ASR_NAMES[0])
    python, vad = os.getenv('TOWER_VOICE_TTS_PYTHON') or ROOT/'phone-bridge/.venv/bin/python', folder/'silero_vad.onnx'
    if not chosen and time.monotonic()-_sick > SICK_S and (qwen/QWEN_MODEL).is_dir() and (qwen/'env/bin/python').exists():
        found.append((qwen/'env/bin/python', qwen/QWEN_MODEL))
    if model.is_dir():
        found.append((python, model))
    return [[str(python), str(WORKER), str(model), str(vad)] for python, model in found], vad


def _is_qwen(args):
    return Path(args[2]).name == QWEN_MODEL


def sharp():
    """电脑上有没有比手机听得准的识别。"""
    return windows.on() or any(map(_is_qwen, _commands()[0]))


def rouse():
    """用户一开口就备好：交给 Windows 听就叫它起来，这台电脑不装模型。"""
    if not windows.warm():
        warm()


def warm(args=None):
    """用户一开口就先把模型装好（要一到几秒），说完时直接识别；已在跑就不重复起，只告诉它又有人开口，别在说话途中退出。"""
    global _worker
    args = args or next(iter(_commands()[0]), None)
    if not args:
        return None
    with _START_LOCK:
        if _worker and _worker[0] == args and _worker[1].poll() is None:
            try:
                _worker[1].stdin.write(b'\n')
                _worker[1].stdin.flush()
                return _worker[1]
            except OSError as error:                  # 刚好在退出：下面重开
                log(f'{_engine(args)} warm {type(error).__name__}', -1)
        if _worker:
            _worker[1].kill()
        try:
            _worker = args, subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                             env={**os.environ, 'MallocLargeCache':'0'})     # 装模型时临时用的内存立刻还给系统，压低峰值
        except OSError as error:
            _worker = None
            log(f'{_engine(args)} {type(error).__name__}', -1)
            return None
        return _worker[1]


def _engine(args):
    return 'qwen3_asr' if _is_qwen(args) else 'sherpa_onnx'


def _ask(wav, seconds, names=(), args=None):
    """识别一段；进程恰好空闲退出时重开一次，还不行返回 None；卡住就抛超时，不再试别的，好让后面整句轮得上。"""
    for _ in range(2):
        process, start = warm(args), time.monotonic()
        if not process:
            return None
        try:
            process.stdin.write(('\t'.join([str(wav), *(' '.join(name.split()) for name in names)])+'\n').encode())
            process.stdin.flush()
            answered = select.select([process.stdout], [], [], (10 if args and _is_qwen(args) else 15)+seconds/4)[0]
            text = json.loads(process.stdout.readline() or b'null') if answered else None
        except (OSError, ValueError):
            answered, text = True, None
        log(f'{_engine(_worker[0]) if _worker else "sherpa_onnx"} {time.monotonic()-start:.2f}s', 0 if text is not None else -1)
        if text is not None:
            return text.strip()
        process.kill()
        process.wait()
        if not answered:
            raise TimeoutError
    return None


def _recognize(wav, names=()):
    """返回文字、「确认过是人声」、是不是千问听的；缺人声模型或落到备用识别时噪声也会变成字，不能直接当指令。"""
    global _sick
    text = windows.hear(wav.read_bytes(), names) if windows.on() else None
    if text is not None:
        return text, True, True
    commands, vad = _commands()
    for args in commands:
        try:
            text = _ask(wav, wav.stat().st_size/32000, names, args)
        except TimeoutError:
            if not _is_qwen(args):
                raise
            text = None
        if text is not None:
            return text, vad.is_file(), _is_qwen(args)
        if _is_qwen(args):
            _sick = time.monotonic()
    args = [str(Path.home()/'.local/bin/mlx_whisper'), str(wav), '--model', 'mlx-community/whisper-small-mlx',
            '--language', 'zh', '--output-format', 'txt', '--output-dir', str(wav.parent)]
    output = _audio_command('mlx_whisper', args, 60, env={**os.environ, 'HF_HUB_OFFLINE':'1'})
    if output is not None:
        return wav.with_suffix('.txt').read_text(encoding='utf-8').strip(), False, False
    return None, False, False


def _ready(audio_bytes):
    """网页传来的本来就是 16k 单声道完整录音，不用再转码。"""
    try:
        with wave.open(io.BytesIO(audio_bytes)) as clip:
            return (clip.getframerate(), clip.getnchannels(), clip.getsampwidth()) == (16000, 1, 2) \
                and len(clip.readframes(clip.getnframes())) == clip.getnframes()*2 > 0
    except (wave.Error, EOFError):
        return False


def tidy(text):
    """同音，语音里说的都是会话。"""
    return text.replace('绘画', '会话')


def glimpse(audio_bytes, hints=tuple):
    """用户正说着，先听听看，只为显示：只用 Windows，没装好、正听着别的都返回 None，不等也不换 Mac。hints 用得上才去算。"""
    if not windows.ready() or not _ready(audio_bytes) or not _ASR_LOCK.acquire(blocking=False):
        return None
    try:
        text = windows.hear(audio_bytes, hints(), live=True)
        return text and tidy(text).rstrip('。')      # 还没说完，先别写句号
    finally:
        _ASR_LOCK.release()


@operation
def transcribe(audio_bytes, content_type='', names=()):
    if not audio_bytes or len(audio_bytes) > MAX_AUDIO_BYTES:
        return dict(ok=False, error='请上传不超过 10 MB 的录音')
    if not _ASR_LOCK.acquire(timeout=WAIT_S):     # 用户接着说时，上一段提前识别可能还没跑完
        return dict(ok=False, error='正在识别另一段录音，请稍后重试')
    try:
        with tempfile.TemporaryDirectory() as folder:
            wav = Path(folder)/'voice.wav'
            args = [os.getenv('TOWER_FFMPEG') or '/opt/homebrew/bin/ffmpeg', '-nostdin', '-v', 'error',
                    '-protocol_whitelist', 'pipe', '-i', 'pipe:0', '-vn', '-t', '181',
                    '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(wav)]
            if _ready(audio_bytes):
                wav.write_bytes(audio_bytes)
            elif _audio_command('ffmpeg', args, 15, input=audio_bytes) is None or not wav.is_file():
                return dict(ok=False, error='录音转码失败，请检查音频格式和本机 ffmpeg')
            if wav.stat().st_size > 180 * 32000 + 1024:
                return dict(ok=False, error='录音请控制在 3 分钟内')
            text, sure, qwen = _recognize(wav, names)
            if text:
                result = dict(ok=True, text=tidy(text), **(dict(sharp=True) if qwen else {}))
                return result if sure else dict(result, unsure=True)
            if text == '':
                return dict(ok=False, quiet=True, error='没有听清，请重试')
    except (OSError, UnicodeError):
        log('ASR I/O', -1)
    finally:
        _ASR_LOCK.release()
    return dict(ok=False, error='本机语音识别不可用，请检查离线模型')
