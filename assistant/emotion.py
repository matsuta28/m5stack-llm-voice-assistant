"""応答の感情タグ。

PC の LLM に、答えの先頭へ [happy] のようなタグを 1 つ付けさせる。
タグは読み上げず、声のスタイル(VOICEVOX)と顔の表情を選ぶのに使う。
使えるタグは設定の remote.emotions(タグ名 → VOICEVOX のスタイル ID)で決まる。
"""

import re

DEFAULT = "normal"

# LLM に伝える、タグの意味
HINTS = {
    "normal": "ふつう",
    "happy": "うれしい、楽しい",
    "angry": "怒り、不満",
    "sad": "悲しい、残念、申し訳ない",
    "whisper": "ないしょ話、こわい話",
}

_TAG = re.compile(r"^\s*[\[［【(（]\s*([A-Za-z_]+)\s*[\]］】)）]\s*")


def prompt_suffix(names):
    """システムプロンプトに足す、タグの付け方の指示。"""
    if not names:
        return ""
    tags = "、".join(f"[{n}] {HINTS.get(n, n)}" for n in names)
    # 例文は入れない(口調は設定の system_prompt で決めるので、ここで引っぱらない)
    return ("答えの先頭に、気持ちを表すタグを必ず1つだけ付けること。"
            f"使えるタグ: {tags}。タグのすぐあとに答えを続ける。")


def split(sentence, names):
    """文の先頭のタグを外す。(タグ名 または None, 残りの文) を返す。

    知らないタグも外す(読み上げないため)が、その場合のタグ名は None。
    """
    m = _TAG.match(sentence)
    if not m:
        return None, sentence
    name = m.group(1).lower()
    return (name if name in names else None), sentence[m.end():]
