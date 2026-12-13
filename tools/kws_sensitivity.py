"""起動語の感度を変える(端末上で実行)。

  python3 tools/kws_sensitivity.py                 # 現在値を表示
  python3 tools/kws_sensitivity.py 0.1 2.0         # threshold と score を設定
  python3 tools/kws_sensitivity.py --restore       # 元に戻す

threshold は小さいほど、score は大きいほど反応しやすい(既定は 0.25 と 1.0)。
モデルの設定ファイルを書き換える。初回は .orig にバックアップを取る。
"""

import json
import pathlib
import shutil
import sys

MODEL = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
PATH = pathlib.Path("/opt/m5stack/data") / MODEL / (MODEL + ".json")
BACKUP = PATH.with_suffix(".json.orig")


def main():
    args = sys.argv[1:]
    if args == ["--restore"]:
        if BACKUP.exists():
            shutil.copy2(BACKUP, PATH)
            print("restored")
        return
    cfg = json.loads(PATH.read_text(encoding="utf-8"))
    params = cfg["mode_param"]
    if len(args) == 2:
        if not BACKUP.exists():
            shutil.copy2(PATH, BACKUP)
        params["keywords_threshold"] = float(args[0])
        params["keywords_score"] = float(args[1])
        PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=4), encoding="utf-8")
    print("keywords_threshold =", params.get("keywords_threshold", "(既定 0.25)"))
    print("keywords_score =", params.get("keywords_score", "(既定 1.0)"))


if __name__ == "__main__":
    main()
