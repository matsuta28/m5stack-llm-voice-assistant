"""診断用: スピーカーが鳴っている間、マイクの入力がどうなるかを測る(端末上で実行)。

  python3 tools/cap_probe.py [--tone 秒] [--total 秒]

StackFlow が配っているマイク音声(ipc:///tmp/llm/pcm.cap.socket)を横から受け取り、
0.5 秒ごとの音量を表示する。途中でテスト音を鳴らし、その間の変化を見る。
アシスタントが動いていて、マイクが使われている状態で実行する。
"""

import argparse
import math
import pathlib
import random
import struct
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from assistant.player import Player  # noqa: E402

CAP_URL = "ipc:///tmp/llm/pcm.cap.socket"
RATE = 16000


def rms(raw):
    n = len(raw) // 2
    if n == 0:
        return 0
    values = struct.unpack("<%dh" % n, raw[:n * 2])
    return int(math.sqrt(sum(v * v for v in values) / n))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tone", type=float, default=3.0)
    parser.add_argument("--total", type=float, default=8.0)
    parser.add_argument("--level", type=float, default=0.3)
    parser.add_argument("--signal", choices=["tone", "noise"], default="noise",
                        help="noise のほうが話し声に近く、エコー除去の効きを見やすい")
    args = parser.parse_args()

    import zmq
    sock = zmq.Context.instance().socket(zmq.SUB)
    sock.setsockopt(zmq.SUBSCRIBE, b"")
    sock.setsockopt(zmq.RCVTIMEO, 100)
    sock.connect(CAP_URL)
    player = Player.create()

    n = int(RATE * args.tone)
    if args.signal == "tone":
        samples = [int(32767 * args.level * math.sin(2 * math.pi * 440 * i / RATE)) for i in range(n)]
    else:
        rnd = random.Random(0)
        samples = [int(32767 * args.level * rnd.uniform(-1, 1)) for _ in range(n)]
    tone = struct.pack("<%dh" % n, *samples)

    start = time.monotonic()
    played = False
    bucket, bucket_start, frames = b"", start, 0
    print("時刻   状態    フレーム数  音量(RMS)")
    while time.monotonic() - start < args.total:
        now = time.monotonic()
        if not played and now - start >= 2.0:
            player.play(tone)
            played = True
        try:
            bucket += sock.recv()
            frames += 1
        except zmq.Again:
            pass
        if now - bucket_start >= 0.5:
            t = now - start
            state = "再生中" if played and t - 2.0 <= args.tone else "無音  "
            print("%4.1f   %s  %6d  %8d" % (t, state, frames, rms(bucket)))
            bucket, bucket_start, frames = b"", now, 0


if __name__ == "__main__":
    main()
