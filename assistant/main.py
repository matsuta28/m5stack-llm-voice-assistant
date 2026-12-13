"""オフライン音声アシスタント本体。

  python3 -m assistant.main            # 音声で会話(起動語 → 質問)
  python3 -m assistant.main --text     # キーボードで質問(マイク無しで試す)
  python3 -m assistant.main --host 192.168.x.x   # PC から LAN 越しに動かす
"""

import argparse
import datetime
import sys

from . import config
from .pipeline import PACKAGE_HINTS, Pipeline, missing_models
from .stackflow import StackFlow, StackFlowError

WEEKDAYS = "月火水木金土日"


def local_answer(text, now=None):
    """LLM に任せると不正確になる質問は、ここで確実に答える。該当しなければ None。"""
    now = now or datetime.datetime.now()
    if "何時" in text:
        return f"{now.hour}時{now.minute}分です。"
    if "何日" in text or "日付" in text or "何曜日" in text:
        return f"{now.month}月{now.day}日、{WEEKDAYS[now.weekday()]}曜日です。"
    return None


def recognized_text(msg):
    """whisper の出力メッセージから文字列を取り出す。まだ途中なら None。"""
    data = msg.get("data")
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, dict):  # ストリーム形式の場合は確定分だけ使う
        if data.get("finish", True):
            return str(data.get("delta", "")).strip()
    return None


def handle_question(pipeline, text):
    answer = local_answer(text)
    if answer:
        print(f"アシスタント: {answer}")
        pipeline.say(answer)
    else:
        print("アシスタント: ", end="", flush=True)
        pipeline.ask(text)


def print_llm_delta(msg):
    """LLM のストリームを表示する。応答が終わったら True。"""
    data = msg.get("data")
    if isinstance(data, dict):
        print(data.get("delta", ""), end="", flush=True)
        if data.get("finish"):
            print()
            return True
        return False
    if isinstance(data, str) and data != "None":
        print(data)
    return True


def report_error(msg):
    error = msg.get("error") or {}
    if error.get("code", 0) != 0:
        print(f"\n[{msg.get('work_id')}] エラー {error.get('code')}: {error.get('message')}",
              file=sys.stderr)
        return True
    return False


def run_voice(client, pipeline, cfg):
    print(f"準備完了。「{cfg['wake_word']}」と呼びかけてから話してください。(Ctrl+C で終了)")
    while True:
        msg = client.next_event(timeout=1.0)
        if msg is None or report_error(msg):
            continue
        work_id = msg.get("work_id", "")
        if work_id == pipeline.kws:
            print("\n(起動語を検出。どうぞ)")
        elif work_id == pipeline.whisper:
            text = recognized_text(msg)
            if text:
                print(f"あなた: {text}")
                handle_question(pipeline, text)
        elif work_id == pipeline.llm:
            print_llm_delta(msg)


def run_text(client, pipeline):
    print("準備完了。質問を入力してください。(空行か Ctrl+C で終了)")
    while True:
        text = input("あなた: ").strip()
        if not text:
            return
        handle_question(pipeline, text)
        if local_answer(text):
            continue
        while True:  # LLM の応答が終わるまで読む
            msg = client.next_event(timeout=60.0)
            if msg is None:
                print("\n(応答がタイムアウトしました)")
                break
            if report_error(msg):
                break
            if msg.get("work_id") == pipeline.llm and print_llm_delta(msg):
                break


def main(argv=None):
    parser = argparse.ArgumentParser(description="LLM630 オフライン音声アシスタント")
    parser.add_argument("--config", help="設定ファイル(既定は config.json)")
    parser.add_argument("--host", help="StackFlow のホスト(設定ファイルより優先)")
    parser.add_argument("--text", action="store_true", help="キーボード入力で試す")
    parser.add_argument("--reset", action="store_true",
                        help="開始前に StackFlow を再起動して、残っているユニットを片付ける")
    args = parser.parse_args(argv)

    cfg = config.load(args.config)
    host = args.host or cfg["host"]
    voice = not args.text

    try:
        client = StackFlow(host, cfg["port"])
    except OSError as e:
        sys.exit(f"{host}:{cfg['port']} に接続できません: {e}")

    pipeline = Pipeline(client, cfg, voice=voice)
    try:
        client.ping()
        if args.reset:
            print("StackFlow を再起動中…")
            client.reset()
        missing = missing_models(client, cfg, voice=voice)
        if missing:
            print("端末に見つからないモデルがあります:", file=sys.stderr)
            for name in missing:
                hint = PACKAGE_HINTS.get(name, "apt list | grep llm-model で探してください")
                print(f"  {name}  →  {hint}", file=sys.stderr)
        pipeline.build()
        if voice:
            run_voice(client, pipeline, cfg)
        else:
            run_text(client, pipeline)
    except (KeyboardInterrupt, EOFError):
        print("\n終了します。")
    except StackFlowError as e:
        sys.exit(f"StackFlow がエラーを返しました: {e}")
    except (ConnectionError, TimeoutError) as e:
        sys.exit(f"通信エラー: {e}")
    finally:
        pipeline.teardown()
        client.close()


if __name__ == "__main__":
    main()
