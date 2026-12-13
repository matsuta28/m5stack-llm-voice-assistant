"""スピーカーの確認用: 日本語の文を読み上げさせる。

  python3 tools/say.py [--host ホスト] [--repeat 回数] [--volume 0.0-1.0] [文]
  python3 tools/say.py --remote [--speaker ID] [文]   # PC の VOICEVOX の声で(端末上でのみ)
"""

import argparse
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assistant import config  # noqa: E402
from assistant.stackflow import StackFlow  # noqa: E402


def say_remote(cfg, args):
    from assistant.player import Player
    from assistant.remote import Remote

    rcfg = dict(cfg["remote"], enabled=True)
    if args.speaker is not None:
        rcfg["speaker"] = args.speaker
    remote = Remote(rcfg)
    if not remote.reachable():
        sys.exit(f"PC のサーバーに繋がりません: {rcfg['llm_url']} / {rcfg['tts_url']}")
    player = Player.create()
    if player is None:
        sys.exit("スピーカーを直接鳴らせません(端末上で実行し、python3-zmq が必要です)")
    print("音声ユニットのアクション:", player.actions())
    for i in range(args.repeat):
        started = time.monotonic()
        pcm = remote.synthesize(args.text)
        player.play(pcm)
        print(f"{i + 1}/{args.repeat}: 合成 {time.monotonic() - started:.2f} 秒、"
              f"音声 {len(pcm) / 32000:.1f} 秒: {args.text}", flush=True)
        time.sleep(len(pcm) / 32000 + 1.0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("text", nargs="?", default="こんにちは。音声のテストです。聞こえますか。")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--volume", type=float)
    parser.add_argument("--interval", type=float, default=7.0)
    parser.add_argument("--remote", action="store_true", help="PC の VOICEVOX で合成する")
    parser.add_argument("--speaker", type=int, help="VOICEVOX の話者 ID")
    args = parser.parse_args()

    cfg = config.load()
    if args.remote:
        say_remote(cfg, args)
        return
    audio = dict(cfg["audio"])
    if args.volume is not None:
        audio["playVolume"] = args.volume

    client = StackFlow(args.host)
    client.request("audio", "setup", "audio.setup", audio)
    tts = client.setup("melotts", {
        "model": cfg["tts_model"],
        "response_format": "sys.pcm",
        "input": "tts.utf-8.stream",
        "enoutput": False,
    })
    try:
        for i in range(args.repeat):
            client.send(tts, "inference", "melotts.utf-8.stream",
                        {"delta": args.text, "index": 0, "finish": True})
            print(f"{i + 1}/{args.repeat}: {args.text}", flush=True)
            time.sleep(args.interval)
    finally:
        client.exit(tts)
        client.close()


if __name__ == "__main__":
    main()
