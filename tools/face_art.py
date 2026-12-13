"""顔の飾り(ドット絵)を作る。PC 用の見本 PNG と、本体用のヘッダー(art.h)を同じデータから出す。

  python tools/face_art.py 見本.png m5stack-face/src/art.h

絵を変えたいときは、このファイルの文字の並びを直して、もう一度実行する。
"""
import math, struct, sys, zlib
CELL = 4   # ドット 1 個の大きさ(画面の点)
PAL = {'o': (30, 95, 35), 'b': (112, 192, 62), 'h': (190, 238, 130), 's': (72, 150, 48),
       'p': (255, 128, 150), 'g': (70, 150, 55), 'w': (255, 255, 255), 'x': (110, 110, 110), 'r': (255, 70, 70)}

def pod():
    # 左上の角に置くさや。左下から右上へ斜めに、豆 3 粒
    Wc, Hc = 18, 17
    beans = [(5.0, 11.8), (8.6, 8.2), (12.2, 4.6)]
    def inside(x, y):
        if any((x - cx) ** 2 + (y - cy) ** 2 <= 3.3 ** 2 for cx, cy in beans): return True
        # 両端のとがり
        for (tx, ty), (cx, cy) in (((1.0, 15.8), beans[0]), ((16.2, 0.6), beans[2])):
            for k in range(11):
                t = k / 10; px, py = cx + (tx - cx) * t, cy + (ty - cy) * t
                if (x - px) ** 2 + (y - py) ** 2 <= (2.6 * (1 - t) + 0.5) ** 2: return True
        return False
    g = [['.'] * Wc for _ in range(Hc)]
    for y in range(Hc):
        for x in range(Wc):
            if inside(x, y): g[y][x] = 'b'
    out = [row[:] for row in g]
    for y in range(Hc):
        for x in range(Wc):
            if g[y][x] == 'b':
                edge = any(not (0 <= x + dx < Wc and 0 <= y + dy < Hc) or g[y + dy][x + dx] == '.'
                           for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                if edge: out[y][x] = 'o'
                else:
                    for cx, cy in beans:
                        d = (x - cx, y - cy)
                        if abs(d[0] + 1) <= 0.7 and abs(d[1] + 1) <= 0.7: out[y][x] = 'h'
                        elif d[0] >= 1 and d[1] >= 1 and d[0] ** 2 + d[1] ** 2 <= 3.3 ** 2: out[y][x] = 's'
    return [''.join(r) for r in out]

SPROUT = [
    ".oo.....oo.",
    "obbo...obbo",
    "obhbo.obhbo",
    ".obbbobbbo.",
    "..oobbboo..",
    "....obo....",
    "....obo....",
    "....obo....",
    ".....o.....",
]
CORNER = [   # 左上の角のかざり
    "gggg.g",
    "g.....",
    "g.g...",
    "g.....",
    "......",
    "g.....",
]
CHEEK = [
    ".ppppp.",
    "ppppppp",
    ".ppppp.",
]
WIFI = [
    ".wwwww.",
    "w.....w",
    "..www..",
    ".w...w.",
    "...w...",
]
def recolor(rows, c): return [r.replace('w', c) for r in rows]
ART = {'POD': pod(), 'SPROUT': SPROUT, 'CORNER': CORNER, 'CHEEK': CHEEK, 'WIFI': WIFI}
# 置く場所(ドット単位、80×60 の中)。mirror は左右反転、flip は上下反転
PLACE = [('POD', 3, 2, 0, 0), ('POD', 59, 2, 1, 0), ('SPROUT', 34, 3, 0, 0),
         ('CORNER', 1, 1, 0, 0), ('CORNER', 73, 1, 1, 0), ('CORNER', 1, 53, 0, 1), ('CORNER', 73, 53, 1, 1),
         ('CHEEK', 14, 28, 0, 0), ('CHEEK', 59, 28, 0, 0), ('WIFI', 4, 50, 0, 0)]

if __name__ == '__main__':
    W, H = 320, 240
    img = [[(0, 0, 0)] * W for _ in range(H)]
    for name, cx, cy, mirror, flip in PLACE:
        rows = ART[name]
        rows = rows[::-1] if flip else rows
        for y, row in enumerate(rows):
            row = row[::-1] if mirror else row
            for x, ch in enumerate(row):
                if ch == '.': continue
                for py in range(CELL):
                    for px in range(CELL):
                        img[(cy + y) * CELL + py][(cx + x) * CELL + px] = PAL[ch]
    def circle(cx, cy, r, c):
        for y in range(cy - r, cy + r + 1):
            for x in range(cx - r, cx + r + 1):
                if (x - cx) ** 2 + (y - cy) ** 2 <= r * r: img[y][x] = c
    circle(90, 93, 8, (255, 255, 255)); circle(230, 96, 8, (255, 255, 255))
    for y in range(146, 150):
        for x in range(118, 208): img[y][x] = (255, 255, 255)
    S = 2
    raw = b"".join(b"\0" + b"".join(bytes(p) * S for p in row) for row in img for _ in range(S))
    ch = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    open(sys.argv[1], "wb").write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", W*S, H*S, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))
    if len(sys.argv) > 2:
        out = ["// ドット絵のデータ。1 文字がドット 1 個(画面の 4×4 点)。'.' は透明。",
               "// o=ふち b=さやの緑 h=つや s=かげ p=ほっぺ g=角のかざり w=Wi-Fi の印", "#pragma once", ""]
        for name, rows in ART.items():
            out.append("static const char *const ART_%s[] = {" % name)
            out += ['    "%s",' % r for r in rows]
            out.append("};")
            out.append("static const int ART_%s_ROWS = %d;" % (name, len(rows)))
            out.append("")
        open(sys.argv[2], "w", encoding="utf-8", newline="\n").write("\n".join(out))
