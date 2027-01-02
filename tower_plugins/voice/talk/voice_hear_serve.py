"""常驻听写，放在 Windows 上由 ssh 拉起；对面断开就退出，显存内存都还回去。

同一个文件夹里要有：voice_sherpa.py、silero_vad.onnx、llama/（llama.cpp 的 Vulkan 版）、models/（千问的两个 gguf）；Python 里要有 numpy、sherpa-onnx、zhconv。
标准输入一次一段：一行 JSON（size、names），后面跟着 size 字节的 wav；回一行 JSON（ok、text），没有人声 text 是空的。装好时先主动发一行 ready。
录音和文字都不落盘，日志只记多长、用了多久。"""
import base64
import ctypes
import io
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL, EARS = 'Qwen3-ASR-0.6B-Q8_0.gguf', 'mmproj-Qwen3-ASR-0.6B-BF16.gguf'
LOAD_S = 40
IDLE_S = 3600                    # 平时 Mac 闲半小时就断开；连接断了却没人知会时，这边自己走
LOG_BYTES = 2**20                # 日志超过 1MB 就换新的，只留上一份


def tie(process):
    """让系统看着：这个脚本不管怎么没的，识别程序都跟着退，不会占着显存没人管。"""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    job, limits = ctypes.c_void_p(kernel.CreateJobObjectW(None, None)), (ctypes.c_uint64*18)()      # JOBOBJECT_EXTENDED_LIMIT_INFORMATION 共 144 字节
    limits[2] = 0x2000           # KILL_ON_JOB_CLOSE
    if not kernel.SetInformationJobObject(job, 9, limits, ctypes.sizeof(limits)) \
            or not kernel.AssignProcessToJobObject(job, ctypes.c_void_p(int(process._handle))):
        raise ctypes.WinError(ctypes.get_last_error())
    return job                   # 句柄留着，脚本一退系统就收


class Engine:
    def __init__(self, folder, output):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            self.address = f'127.0.0.1:{probe.getsockname()[1]}'
        self.key = secrets.token_hex(16)
        self.process = subprocess.Popen(
            [str(folder/'llama/llama-server.exe'), '-m', str(folder/'models'/MODEL), '--mmproj', str(folder/'models'/EARS), '-ngl', '99',
             '-c', '2048', '-np', '1', '--host', '127.0.0.1', '--port', self.address.split(':')[1]],
            stdin=subprocess.DEVNULL, stdout=output, stderr=output, env={**os.environ, 'LLAMA_API_KEY': self.key})
        try:
            self.job, until = tie(self.process), time.monotonic()+LOAD_S
            while True:
                try:
                    self._call('/health')
                    break
                except OSError:
                    if self.process.poll() is not None or time.monotonic() > until:
                        raise
                    time.sleep(.1)
            self.marker = self._call('/props')['media_marker']
        except BaseException:
            self.process.kill()
            raise

    def _call(self, path, body=None):
        request = urllib.request.Request(f'http://{self.address}{path}', data=body and json.dumps(body).encode(),
                                         headers={'Content-Type': 'application/json', 'Authorization': 'Bearer '+self.key})
        with urllib.request.urlopen(request, timeout=10) as answer:
            return json.load(answer)

    def hear(self, wav, seconds, hint):
        prompt = f'<|im_start|>system\n{hint or ""}<|im_end|>\n<|im_start|>user\n<|audio_start|>{self.marker}<|audio_end|><|im_end|>\n' \
                 '<|im_start|>assistant\nlanguage Chinese<asr_text>'
        return self._call('/completion', dict(prompt=dict(prompt_string=prompt, multimodal_data=[base64.b64encode(wav).decode()]),
                                              n_predict=60+int(seconds*12), temperature=0))['content']


def recognizer(engine, vad):
    import numpy as np
    import zhconv

    import voice_sherpa as shared
    voices = shared._voice_config(vad)

    def recognize(wav, names):
        samples = shared._samples(io.BytesIO(wav))
        if not shared._spoken(samples, voices):
            return ''
        names = [name.replace('<|', '') for name in names]
        return zhconv.convert(shared.careful(lambda _, hinted: engine.hear(wav, len(samples)/16000, shared.hint(hinted)), samples, names), 'zh-hans')
    for seconds in (1, 5):       # 头一次要多花点时间，先跑掉
        engine.hear(shared.packed(np.zeros(16000*seconds, dtype='<i2')), seconds, None)
    return recognize


def serve(recognize, alive, lines, send, log, rest=lambda: None):
    """一段一段听，直到对面断开或识别程序没了。rest：又听完一段，重新算闲了多久。"""
    while line := lines.readline():
        rest()
        start, head = time.perf_counter(), json.loads(line)
        wav = lines.read(head['size'])
        if len(wav) < head['size']:
            break
        try:
            text = recognize(wav, head['names'])
            log('听', round(len(wav)/32000, 1), '秒录音 用', round(time.perf_counter()-start, 2), '' if text else '没有话')
            send(ok=True, text=text)
        except Exception as error:
            log('没听成', type(error).__name__, str(error)[:200])
            send(ok=False, why=type(error).__name__)
            if not alive():
                return log('识别程序没了，退出')
    log('对面断开，退出')


def _fresh(path):
    if path.exists() and path.stat().st_size > LOG_BYTES:
        os.replace(path, path.with_suffix('.log.1'))
    return open(path, 'a', encoding='utf8', buffering=1)


class Idle:
    """太久没有一句话就走人：Mac 睡着、断网时连接可能一直不断开，内存显存不能一直占着。"""

    def __init__(self, seconds, leave):
        self.last, self.leave = time.monotonic(), leave
        threading.Thread(target=self._watch, args=(seconds,), daemon=True).start()

    def rest(self):
        self.last = time.monotonic()

    def _watch(self, seconds):
        while (left := self.last+seconds-time.monotonic()) > 0:
            time.sleep(left)
        self.leave()


def main():
    lines, logs = sys.stdin.buffer, HERE/'logs'
    logs.mkdir(exist_ok=True)
    note, run, engine = _fresh(logs/'hear.log'), time.strftime('%m%d%H%M%S'), None

    def log(*words):
        print(time.strftime('%Y-%m-%d %H:%M:%S'), run, *words, file=note)

    def send(**head):
        sys.stdout.buffer.write(json.dumps(head).encode()+b'\n')
        sys.stdout.buffer.flush()
    start = time.perf_counter()
    try:
        with open(logs/'llama.log', 'w', encoding='utf8') as output:      # 只留这一次的，里面没有听到的话
            engine = Engine(HERE, output)
        recognize = recognizer(engine, HERE/'silero_vad.onnx')
        log('能听了', round(time.perf_counter()-start, 1), '秒')
        send(ok=True, ready=True)

        def leave():
            log('太久没有话，退出')
            engine.process.kill()
            os._exit(0)
        serve(recognize, lambda: engine.process.poll() is None, lines, send, log, Idle(IDLE_S, leave).rest)
    except Exception as error:   # 缺文件、显存不够：说清楚再退，那边换 Mac 听
        log('没装好', type(error).__name__, str(error)[:200])
        send(ok=False, why='没装好 '+type(error).__name__)
        sys.exit(1)
    finally:
        if engine:
            engine.process.kill()


if __name__ == '__main__':
    main()
