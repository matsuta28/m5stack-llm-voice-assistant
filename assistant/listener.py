"""マイクの音から 1 発話を切り出す。重ねた M5Stack のボタンも、ここで受け取る。

StackFlow の音声ユニットは、マイクの音(16kHz・16bit・モノラル、10 ミリ秒ずつ)を
ipc:///tmp/llm/pcm.cap.socket で配っている。これを横から受け取り、begin() が
呼ばれたら「話し始め〜話し終わり」を音量で判定して録音する。

ボタンは、M5Stack 本体が UART で送る次の JSON を StackFlow が kws ユニット宛てに
配るので、同じ宛先を一緒に聞いて拾う(kws 自身はこのメッセージを読まない):

  {"request_id":"button","work_id":"kws.1000","action":"inference",
   "object":"button.press","data":"A"}

結果は events(queue)に積む:
  ("button", "A")   ボタンが押された
  ("audio", pcm)    1 発話を録り終えた
  ("silence", None) 待ったが、何も話されなかった

どちらも公開 API ではなく StackFlow のソースから読み取った仕様。端末上でのみ動く。
"""

import audioop
import collections
import glob
import json
import os
import queue
import threading

CAP_SOCKET = "/tmp/llm/pcm.cap.socket"
BUTTON_SOCKETS = "/tmp/llm/*.sock.kws.inference_url"
FRAME = 0.01  # 1 回に届く音の長さ(秒)


class Listener(threading.Thread):
    def __init__(self, cfg=None):
        super().__init__(daemon=True)
        cfg = cfg or {}
        self.level = cfg.get("level", 80)            # これより大きい音を声とみなす(下限)
        self.silence = cfg.get("silence", 0.9)       # 話し終わりとみなす無音の長さ(秒)
        self.wait = cfg.get("wait", 6.0)             # 話し始めを待つ長さ(秒)
        self.max = cfg.get("max", 15.0)              # 1 発話の上限(秒)
        self.events = queue.Queue()
        self._lock = threading.Lock()
        self._recording = False
        self._reset()

    @classmethod
    def create(cls, cfg=None):
        """使える環境(端末上)なら Listener を、そうでなければ None を返す。

        ユニットを組み立て終えてから start() を呼ぶこと(ソケットがそのとき出来る)。
        """
        if not os.path.isdir(os.path.dirname(CAP_SOCKET)):
            return None
        try:
            import zmq  # noqa: F401  端末にしか無い
        except ImportError:
            return None
        return cls(cfg)

    # --- 外から呼ぶ ---------------------------------------------------

    @property
    def recording(self):
        return self._recording

    def begin(self, skip=0.0):
        """録音を始める。skip 秒は捨てる(止めた直後のスピーカーの音を拾わないため)。"""
        with self._lock:
            self._reset()
            self._skip = int(skip / FRAME)
            self._preroll = skip <= 0
            self._recording = True

    def finish(self):
        """話し終わりを待たずに、ここまでの録音で確定する。"""
        with self._lock:
            if self._recording:
                self._emit()

    def cancel(self):
        with self._lock:
            self._recording = False

    # --- 録音 ---------------------------------------------------------

    def _reset(self):
        self._frames = []
        self._count = 0       # 録音を始めてからのフレーム数
        self._voiced = 0      # 声とみなしたフレーム数
        self._quiet = 0       # 声のあと続いている無音のフレーム数
        self._speech = False
        self._threshold = None
        self._skip = 0
        self._preroll = True

    def _emit(self):
        """録音を終え、声が入っていれば events に積む。ロックを持って呼ぶ。"""
        self._recording = False
        if self._speech:
            self.events.put(("audio", b"".join(self._frames)))
        else:
            self.events.put(("silence", None))

    def _on_frame(self, frame, recent, levels):
        level = audioop.rms(frame, 2)
        with self._lock:
            if not self._recording:
                recent.append(frame)
                levels.append(level)
                return
            if self._skip > 0:
                self._skip -= 1
                return
            if self._threshold is None:
                # 直前 2 秒の静かなほうの音量を「部屋の雑音」とみなし、その 4 倍を境にする
                floor = sorted(levels)[len(levels) // 5] if levels else 0
                self._threshold = max(self.level, floor * 4)
                if self._preroll:
                    self._frames = list(recent)[-30:]  # 押す直前の 0.3 秒も入れる
                recent.clear()
            self._frames.append(frame)
            self._count += 1
            if level >= self._threshold:
                self._voiced += 1
                self._quiet = 0
                if self._voiced >= 5:
                    self._speech = True
            elif self._speech:
                self._quiet += 1
            else:
                self._voiced = max(0, self._voiced - 1)
            seconds = self._count * FRAME
            if self._speech and self._quiet * FRAME >= self.silence:
                self._emit()
            elif not self._speech and seconds >= self.wait:
                self._emit()
            elif seconds >= self.max:
                self._emit()

    def _on_button(self, raw):
        try:
            msg = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return
        if msg.get("object") == "button.press":
            self.events.put(("button", str(msg.get("data", ""))))

    def run(self):
        import zmq
        ctx = zmq.Context.instance()
        cap = ctx.socket(zmq.SUB)
        cap.setsockopt(zmq.SUBSCRIBE, b"")
        cap.connect("ipc://" + CAP_SOCKET)
        buttons = ctx.socket(zmq.SUB)
        buttons.setsockopt(zmq.SUBSCRIBE, b"")
        for path in glob.glob(BUTTON_SOCKETS):
            buttons.connect("ipc://" + path)
        poller = zmq.Poller()
        poller.register(cap, zmq.POLLIN)
        poller.register(buttons, zmq.POLLIN)

        recent = collections.deque(maxlen=200)   # 直前 2 秒の音
        levels = collections.deque(maxlen=200)   # その音量
        while True:
            for sock, _ in poller.poll(1000):
                data = sock.recv()
                if sock is cap:
                    self._on_frame(data, recent, levels)
                else:
                    self._on_button(data)
