"""上に重ねた M5Stack 本体(Basic など)の画面に、状態と感情を知らせる。

StackFlow の sys ユニットは、ipc:///tmp/llm/5556.sock に届いたメッセージを
そのまま UART(M5Stack 本体側)へ書き出す。そこへ 1 行の JSON を送る:

  {"face":{"state":"speaking","emotion":"happy","text":"今日の天気は","pc":"1","to":"kws.1000"}}

state  : idle(待機) / listening(聞き取り中) / thinking(考え中) / speaking(話し中)
emotion: 設定 remote.emotions のタグ名(normal, happy, ...)
text   : 聞き取った言葉(吹き出しに出す)。考え中と話し中のあいだだけ付く
pc     : PC の LLM と声(VOICEVOX)で答えられる状態なら "1"。本体は頭に飾りを付ける
to     : 本体のボタンが押されたとき、本体が送り返す宛先(listener.py を参照)

話し中は、再生する音声の大きさも送る。本体はこれに合わせて口を動かす:

  {"lips":{"levels":"0258974210"}}

levels : 80 ミリ秒ごとの口の開き具合(0 = 閉じる 〜 9 = 大きく開く)。
         本体は受け取った瞬間から順に再生するので、音が鳴り始める時刻に合わせて送る

本体側のプログラムは m5stack-face/ にある。本体が無くても害はない(誰も読まないだけ)。
これは公開 API ではなく StackFlow のソースから読み取った仕様。端末上でのみ動く。
"""

import json
import os
import threading
import time

from .level import rms

UART_SOCKET = "/tmp/llm/5556.sock"
LIP_STEP = 0.08   # 口の開き具合 1 つぶんの長さ(秒)。本体側と同じ値にする
MAX_LIPS = 400    # 1 回に送れる個数(本体の受信バッファに収めるため)
MAX_TEXT = 60  # 吹き出しに出す文字数の上限(本体の受信バッファに収めるため)


def clean(text):
    """本体の簡易な JSON 読み取りを壊す文字を除き、長さを切り詰める。"""
    text = "".join(ch for ch in text if ch not in '"\\{}' and ch >= " ")
    return text[:MAX_TEXT]


def lip_levels(pcm, rate=16000):
    """16bit モノラルの PCM から、LIP_STEP ごとの口の開き具合(0〜9 の数字の列)を作る。"""
    size = int(rate * LIP_STEP) * 2
    volumes = [rms(pcm[i:i + size]) for i in range(0, len(pcm), size)]
    peak = max(volumes, default=0)
    if peak <= 0:
        return ""
    # 小さい音でも口が動いて見えるよう、0.6 乗で持ち上げる
    return "".join(str(min(9, int(10 * (v / peak) ** 0.6))) for v in volumes)[:MAX_LIPS]


class Face:
    def __init__(self, socket_path=UART_SOCKET):
        import zmq  # 端末にしか無いので、ここで読み込む
        self._zmq = zmq
        self._sock = zmq.Context.instance().socket(zmq.PUSH)
        self._sock.setsockopt(zmq.LINGER, 0)
        self._sock.setsockopt(zmq.SNDTIMEO, 200)
        self._sock.connect("ipc://" + socket_path)
        self._lock = threading.Lock()
        self.state = None
        self.emotion = "normal"
        self.text = ""       # 聞き取った言葉
        self.target = None   # ボタンの宛先(kws の work_id)
        self.pc = False      # PC の LLM と声で答えられる状態か
        self._sent_at = 0.0

    @classmethod
    def create(cls, cfg):
        """設定で有効、かつ使える環境なら Face を、そうでなければ None を返す。"""
        if not cfg.get("enabled") or not os.path.exists(UART_SOCKET):
            return None
        try:
            return cls()
        except Exception:  # zmq が無い、など
            return None

    def set(self, state, emotion=None, text=None):
        """状態(と感情、聞き取った言葉)を送る。前回と同じなら送らない。

        text は考え中と話し中のあいだ保たれ、待機か聞き取りに戻ると消える。
        失敗しても会話は止めない。
        """
        with self._lock:
            emotion = emotion or ("normal" if state != "speaking" else self.emotion)
            if state not in ("thinking", "speaking"):
                text = ""
            elif text is None:
                text = self.text
            else:
                text = clean(text)
            if (state, emotion, text) == (self.state, self.emotion, self.text):
                return
            self.state, self.emotion, self.text = state, emotion, text
            self._send()

    def lips(self, levels):
        """口の開き具合の列を送る。本体は受け取った瞬間から再生する。"""
        if not levels:
            return
        with self._lock:
            try:
                self._sock.send((json.dumps({"lips": {"levels": levels}}) + "\n").encode("utf-8"))
            except self._zmq.ZMQError:
                pass

    def set_pc(self, ready):
        """PC で答えられる状態かを知らせる。変わったら、すぐ送り直す。"""
        with self._lock:
            if bool(ready) != self.pc:
                self.pc = bool(ready)
                if self.state:
                    self._send()

    def keepalive(self, every=5.0):
        """本体があとから起動しても追いつけるよう、いまの状態を定期的に送り直す。"""
        with self._lock:
            if self.state and time.monotonic() - self._sent_at >= every:
                self._send()

    def _send(self):
        face = {"state": self.state, "emotion": self.emotion, "pc": "1" if self.pc else "0"}
        if self.text:
            face["text"] = self.text
        if self.target:
            face["to"] = self.target
        self._sent_at = time.monotonic()
        try:
            self._sock.send((json.dumps({"face": face}, ensure_ascii=False) + "\n").encode("utf-8"))
        except self._zmq.ZMQError:
            pass
