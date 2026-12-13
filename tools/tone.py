"""再生経路の確認用: PC を使わずに、テスト音(ピッ・ピッ・ピッ)を端末のスピーカーで鳴らす。

  python3 tools/tone.py

assistant/player.py(StackFlow 音声ユニットの内部 RPC)が動くかを確かめる。端末上で実行する。
"""

import math
import pathlib
import struct
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from assistant.player import Player  # noqa: E402

RATE = 16000


def beep(freq, seconds=0.3, gap=0.2, level=0.5):
    n = int(RATE * seconds)
    samples = [int(32767 * level * math.sin(2 * math.pi * freq * i / RATE)) for i in range(n)]
    samples += [0] * int(RATE * gap)
    return struct.pack("<%dh" % len(samples), *samples)


def main():
    player = Player.create()
    if player is None:
        sys.exit("スピーカーを直接鳴らせません(端末上で実行し、python3-zmq が必要です)")
    print("アクション一覧:", player.actions())
    print("キュー再生に対応:", player._queue)
    for freq in (440, 660, 880):
        player.play(beep(freq))
    time.sleep(0.2)
    print("再生中:", player.playing())
    time.sleep(2.0)
    print("再生後:", player.playing())


if __name__ == "__main__":
    main()
