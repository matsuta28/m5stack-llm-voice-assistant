"""音声認識サーバー(faster-whisper)。端末が録音した 1 発話を受け取り、文字にして返す。

  POST /transcribe?language=ja   本文: WAV(16bit)        → {"text": "...", "seconds": 0.4}
  GET  /health                                           → {"model": "...", "device": "cuda"}

環境変数:
  ASR_MODEL   モデル名(既定 large-v3-turbo)。初回起動時にダウンロードされる
  ASR_DEVICE  cuda / cpu / auto(既定 auto: GPU が使えなければ CPU)
  ASR_PROMPT  認識のヒントにする文(固有名詞など)。無くてもよい
"""

import io
import json
import os
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np
from faster_whisper import WhisperModel

MODEL = os.environ.get("ASR_MODEL", "large-v3-turbo")
DEVICE = os.environ.get("ASR_DEVICE", "auto")
PROMPT = os.environ.get("ASR_PROMPT") or None
MAX_BODY = 8 * 1024 * 1024


def load():
    if DEVICE in ("auto", "cuda"):
        try:
            model = WhisperModel(MODEL, device="cuda", compute_type="float16")
            # 読み込めても実行時に失敗することがあるので、無音で 1 回動かして確かめる
            list(model.transcribe(np.zeros(16000, dtype=np.float32), language="ja")[0])
            return model, "cuda"
        except Exception as e:
            if DEVICE == "cuda":
                raise
            print(f"GPU では動かせないので CPU を使います: {e}", flush=True)
    return WhisperModel(MODEL, device="cpu", compute_type="int8"), "cpu"


print(f"モデル {MODEL} を読み込み中…", flush=True)
model, device = load()
lock = threading.Lock()
print(f"準備完了({device})", flush=True)


def decode_wav(body):
    """WAV を 16kHz・モノラルの float32 にする。"""
    with wave.open(io.BytesIO(body)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("16bit の WAV だけ受け付けます")
        rate, channels = w.getframerate(), w.getnchannels()
        samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    samples = samples.astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        n = int(len(samples) * 16000 / rate)
        samples = np.interp(np.linspace(0, len(samples), n, endpoint=False),
                            np.arange(len(samples)), samples).astype(np.float32)
    return samples


def transcribe(samples, language):
    started = time.monotonic()
    with lock:
        segments, _ = model.transcribe(
            samples, language=language, beam_size=5, initial_prompt=PROMPT,
            condition_on_previous_text=False, without_timestamps=True,
            # 声の無い部分を先に除く。無音や雑音を渡すと、whisper は
            # 「ご視聴ありがとうございました」のような文を作ってしまうため
            vad_filter=True)
        text = "".join(s.text for s in segments if s.no_speech_prob < 0.6)
    return text.strip(), time.monotonic() - started


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if urlparse(self.path).path == "/health":
            self.reply(200, {"model": MODEL, "device": device})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        url = urlparse(self.path)
        if url.path != "/transcribe":
            return self.reply(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_BODY:
            return self.reply(413, {"error": "本文が無いか、大きすぎます"})
        body = self.rfile.read(length)
        language = parse_qs(url.query).get("language", ["ja"])[0]
        try:
            samples = decode_wav(body)
        except Exception as e:
            return self.reply(400, {"error": f"WAV を読めません: {e}"})
        try:
            text, seconds = transcribe(samples, language)
        except Exception as e:
            return self.reply(500, {"error": str(e)})
        print(f"{len(samples) / 16000:.1f}秒の音声 → {seconds:.2f}秒: {text}", flush=True)
        self.reply(200, {"text": text, "seconds": round(seconds, 2)})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 50022), Handler).serve_forever()
