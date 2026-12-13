"""重ねた M5Stack の顔を手で切り替える(端末上で実行)。配線と表示の確認用。

  python3 tools/face.py speaking happy
  python3 tools/face.py thinking normal 今日の天気は     # 吹き出しに言葉を出す
  python3 tools/face.py idle

状態: idle / listening / thinking / speaking
感情: normal / happy / angry / sad / whisper
"""

import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from assistant.face import Face  # noqa: E402


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    face = Face.create({"enabled": True})
    if face is None:
        sys.exit("送信先が見つかりません。Module LLM の上で実行してください(python3-zmq が必要)。")
    time.sleep(0.3)  # 接続が確立するのを待つ
    face.set(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None,
             sys.argv[3] if len(sys.argv) > 3 else None)
    time.sleep(0.3)  # 送り終わるのを待つ
    print("送信しました:", face.state, face.emotion, face.text)


if __name__ == "__main__":
    main()
