"""16bit PCM の音量(RMS)を求める。

audioop は速いが Python 3.13 で廃止されたので、無ければ自前で計算する。
"""

import math
import struct

try:
    import audioop
except ImportError:  # Python 3.13 以降
    audioop = None


def rms(pcm):
    if audioop is not None:
        return audioop.rms(pcm, 2)
    n = len(pcm) // 2
    if n == 0:
        return 0
    values = struct.unpack("<%dh" % n, pcm[:n * 2])
    return int(math.sqrt(sum(v * v for v in values) / n))
