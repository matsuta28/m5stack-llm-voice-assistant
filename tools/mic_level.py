"""マイクの確認用: WAV ファイルの音量(RMS とピーク)を表示する。

  python3 tools/mic_level.py /tmp/mic.wav

録音は StackFlow を止めた状態で行う(例):
  timeout -s INT 5 /opt/usr/bin/tinycap /tmp/mic.wav -D 0 -d 0 -c 2 -r 16000 -b 16
"""

import math
import struct
import sys
import wave


def rms(values):
    return int(math.sqrt(sum(v * v for v in values) / max(1, len(values))))


def main():
    try:
        w = wave.open(sys.argv[1])
        n, ch, rate = w.getnframes(), w.getnchannels(), w.getframerate()
        raw = w.readframes(n)
    except (wave.Error, EOFError):
        # tinycap を途中で止めるとヘッダーが書かれない。16kHz・2ch・16bit とみなして読む
        raw = open(sys.argv[1], "rb").read()[44:]
        ch, rate = 2, 16000
        n = len(raw) // (2 * ch)
        raw = raw[:n * 2 * ch]
    data = struct.unpack("<%dh" % (n * ch), raw)
    print("frames=%d ch=%d rate=%d sec=%.1f" % (n, ch, rate, n / rate))
    for c in range(ch):
        x = data[c::ch]
        print("ch%d rms=%d peak=%d mean=%d" % (c, rms(x), max(map(abs, x)), sum(x) // len(x)))
    x = data[0::ch]
    print("per-sec rms ch0:", [rms(x[i:i + rate]) for i in range(0, len(x), rate)])


if __name__ == "__main__":
    main()
