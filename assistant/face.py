"""上に重ねた M5Stack 本体(Basic など)の画面に、状態と感情を知らせる。

StackFlow の sys ユニットは、ipc:///tmp/llm/5556.sock に届いたメッセージを
そのまま UART(M5Stack 本体側)へ書き出す。そこへ 1 行の JSON を送る:

  {"face":{"state":"speaking","emotion":"happy"}}

state  : idle(待機) / listening(聞き取り中) / thinking(考え中) / speaking(話し中)
emotion: 設定 remote.emotions のタグ名(normal, happy, ...)

本体側のプログラムは m5stack-face/ にある。本体が無くても害はない(誰も読まないだけ)。
これは公開 API ではなく StackFlow のソースから読み取った仕様。端末上でのみ動く。
"""

import json
import os
import threading

UART_SOCKET = "/tmp/llm/5556.sock"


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

    @classmethod
    def create(cls, cfg):
        """設定で有効、かつ使える環境なら Face を、そうでなければ None を返す。"""
        if not cfg.get("enabled") or not os.path.exists(UART_SOCKET):
            return None
        try:
            return cls()
        except Exception:  # zmq が無い、など
            return None

    def set(self, state, emotion=None):
        """状態(と感情)を送る。前回と同じなら送らない。失敗しても会話は止めない。"""
        with self._lock:
            emotion = emotion or ("normal" if state != "speaking" else self.emotion)
            if (state, emotion) == (self.state, self.emotion):
                return
            self.state, self.emotion = state, emotion
            line = json.dumps({"face": {"state": state, "emotion": emotion}}) + "\n"
            try:
                self._sock.send(line.encode("utf-8"))
            except self._zmq.ZMQError:
                pass
