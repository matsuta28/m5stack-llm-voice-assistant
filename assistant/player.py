"""端末のスピーカーで PCM を鳴らす(StackFlow の音声ユニットを直接呼ぶ)。

音声ユニット(llm-audio)は端末内の ZeroMQ RPC を持っている:
  接続先: ipc:///tmp/rpc.audio (REQ ソケット)
  送信  : 2 パートのメッセージ [アクション名, データ]
これは公開 API ではなく StackFlow のソースから読み取った仕様なので、
StackFlow の更新で変わる可能性がある。変わったらこのファイルだけ直す。

端末上でのみ動く(python3-zmq が必要)。PC から --host で動かすときは使えない。
"""

import os

RPC_SOCKET = "/tmp/rpc.audio"


class Player:
    def __init__(self, socket_path=RPC_SOCKET, timeout_ms=3000):
        import zmq  # 端末にしか無いので、ここで読み込む
        self._zmq = zmq
        self._ctx = zmq.Context.instance()
        self._url = "ipc://" + socket_path
        self._timeout_ms = timeout_ms
        self._queue = "queue_play" in self.actions()

    @classmethod
    def create(cls):
        """使える環境なら Player を、そうでなければ None を返す。"""
        if not os.path.exists(RPC_SOCKET):
            return None
        try:
            return cls()
        except Exception:  # zmq が無い、応答が無い、など
            return None

    def _call(self, action, data=b""):
        sock = self._ctx.socket(self._zmq.REQ)
        sock.setsockopt(self._zmq.LINGER, 0)
        sock.setsockopt(self._zmq.RCVTIMEO, self._timeout_ms)
        sock.setsockopt(self._zmq.SNDTIMEO, self._timeout_ms)
        try:
            sock.connect(self._url)
            sock.send_multipart([action.encode("utf-8"), data])
            return sock.recv().decode("utf-8", "replace")
        finally:
            sock.close()

    def actions(self):
        """音声ユニットが受け付けるアクション名の一覧。"""
        return self._call("list_action")

    def play(self, pcm):
        """16kHz・16bit・モノラルの PCM を再生キューに積む。"""
        self._call("queue_play" if self._queue else "play_raw", pcm)

    def stop(self):
        """再生を止め、キューを空にする。"""
        self._call("queue_play_stop" if self._queue else "play_stop")

    def playing(self):
        return self._call("audio_status", b"play") == "Running"
