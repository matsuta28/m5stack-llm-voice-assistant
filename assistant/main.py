"""音声アシスタント本体。

  python3 -m assistant.main            # 音声で会話(起動語かボタン → 質問)
  python3 -m assistant.main --text     # キーボードで質問(マイク無しで試す)
  python3 -m assistant.main --host 192.168.x.x   # PC から LAN 越しに動かす

聞き取りは、PC に繋がれば PC の音声認識、繋がらなければ端末内の whisper を使う。
質問への答え方は 3 通りで、上から順に試す。
  1. 時刻・日付など       → 端末の Python が即答
  2. PC に繋がる          → PC の LLM(Ollama)と音声合成(VOICEVOX)
  3. PC に繋がらない      → 端末内の LLM と音声合成(StackFlow)
"""

import argparse
import datetime
import queue
import sys
import threading
import time

from . import config, emotion
from .face import Face, lip_levels
from .listener import Listener
from .pipeline import PACKAGE_HINTS, Pipeline, missing_models
from .player import Player
from .relay import Relay
from .remote import Remote, RemoteError
from .stackflow import StackFlow, StackFlowError

WEEKDAYS = "月火水木金土日"


def local_answer(text, now=None):
    """LLM に任せると不正確になる質問は、ここで確実に答える。該当しなければ None。"""
    now = now or datetime.datetime.now()
    if "何時" in text:
        return f"{now.hour}時{now.minute}分なのだ。"
    if "何日" in text or "日付" in text or "何曜日" in text:
        return f"{now.month}月{now.day}日、{WEEKDAYS[now.weekday()]}曜日なのだ。"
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


def print_llm_delta(msg):
    """端末内 LLM のストリームを表示する。応答が終わったら True。"""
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


class Assistant:
    """質問を受け取り、答え方を選んで実行する。"""

    def __init__(self, pipeline, cfg, remote=None, player=None, face=None, listener=None):
        self.pipeline = pipeline
        self.cfg = cfg
        self.remote = remote
        self.player = player
        self.face = face
        self.listener = listener
        self._face_at = 0.0
        self._play_end = 0.0   # 再生キューに積んだ音声が鳴り終わる見込みの時刻
        self._lip_timers = []
        self.history = []
        self._worker = None
        self._cancel = threading.Event()
        # PC 経由が失敗した質問。StackFlow への送信はメインスレッドだけが行うので、ここに積む
        self.fallbacks = queue.Queue()

    # --- 顔(重ねた M5Stack の画面) ----------------------------------

    def show(self, state, emotion_name=None, text=None):
        """顔の状態を変える。text は聞き取った言葉。顔が無ければ何もしない。"""
        if self.face:
            self._face_at = time.monotonic()
            self.face.set(state, emotion_name, text)

    def tick(self):
        """定期的に呼ぶ。話し終わったら、また聞き逃したら、顔を待機に戻す。"""
        if not self.face:
            return
        self.face.set_pc(bool(self.remote and self.player and self.remote.ready()))
        self.face.keepalive()
        if self.face.state in (None, "idle"):
            return
        if self.listener and self.listener.recording:
            return  # 録音の終わりは listener が知らせる
        now = time.monotonic()
        state = self.face.state
        if state == "speaking":
            busy = self._worker is not None and self._worker.is_alive()
            if not busy and self.player:
                try:
                    busy = self.player.playing()
                except Exception:
                    busy = False
            if busy:
                self._face_at = now
            elif now - self._face_at > 1.5:
                self.show("idle")
        elif now - self._face_at > (12 if state == "listening" else 60):
            self.show("idle")

    # --- 再生 ---------------------------------------------------------

    def play(self, pcm):
        """PCM を再生キューに積み、鳴り始める頃に口の動きを本体へ送る。"""
        self.player.play(pcm)
        now = time.monotonic()
        start = max(now, self._play_end)
        self._play_end = start + len(pcm) / 32000  # 16kHz・16bit・モノラル
        if not self.face:
            return
        delay = start - now + self.cfg.get("face", {}).get("lip_delay", 0.1)
        timer = threading.Timer(delay, self.face.lips, args=(lip_levels(pcm),))
        timer.daemon = True
        self._lip_timers = [t for t in self._lip_timers if t.is_alive()] + [timer]
        timer.start()

    # --- 入口 ---------------------------------------------------------

    def handle(self, text):
        """質問に答え始める。端末内 LLM に渡した場合だけ True(応答はイベントで届く)。"""
        answer = local_answer(text)
        if answer:
            print(f"アシスタント: {answer}")
            self.show("speaking", emotion.DEFAULT)
            self.speak(answer)
            return False
        if self.remote and self.remote.available():
            self.interrupt()
            self._cancel = threading.Event()
            self._worker = threading.Thread(
                target=self._answer_remote, args=(text, self._cancel), daemon=True)
            self._worker.start()
            return False
        self.ask_local(text)
        return True

    def ask_local(self, text):
        print("アシスタント(端末): ", end="", flush=True)
        self.pipeline.ask(text)

    # --- 聞き取り -----------------------------------------------------

    def listen(self, button=False):
        """話している途中なら止めて、録音を始める(起動語かボタンで呼ばれる)。"""
        playing = False
        if self.player:
            try:
                playing = self.player.playing()
            except Exception:
                pass
        self.interrupt(force=True)
        self.show("listening")
        if self.listener:
            # 止めた直後はスピーカーの余韻をマイクが拾うので、少し捨てる
            # ボタンのときは、押す音や振動を声と間違えないよう、最初の少しは判定に使わない
            self.listener.begin(skip=0.4 if playing else 0.0, settle=0.3 if button else 0.0)

    def recognize(self, pcm):
        """録音を文字にする。PC で認識できたら文字列を返す。

        端末の whisper に回した場合は None(結果はイベントで届く)。
        """
        if self.remote and self.remote.asr_available():
            try:
                started = time.monotonic()
                text = self.remote.transcribe(pcm, language=self.cfg.get("language", "ja"))
                via = "、中継" if self.remote.http.via_relay else ""
                print(f"(PC で認識: {len(pcm) / 32000:.1f}秒の音声 → {time.monotonic() - started:.1f}秒{via})")
                return text
            except RemoteError as e:
                print(f"(PC で認識できないので端末で認識します: {e})", file=sys.stderr)
        self.pipeline.transcribe(pcm)
        return None

    def interrupt(self, force=False):
        """話している途中の応答を打ち切る。force なら端末の声も含めて必ず止める。"""
        self._cancel.set()
        for timer in self._lip_timers:
            timer.cancel()
        self._lip_timers = []
        self._play_end = 0.0
        if self.player and (force or self._worker is not None):
            try:
                self.player.stop()
            except Exception as e:  # 再生停止の失敗で会話を止めない
                print(f"(再生停止に失敗: {e})", file=sys.stderr)

    def wait(self, timeout=None):
        if self._worker is not None:
            self._worker.join(timeout)

    # --- 発話 ---------------------------------------------------------

    def speak(self, text):
        """定型の応答をしゃべる。PC が使えれば同じ声で、だめなら端末の声で。"""
        if self.player and self.remote and self.remote.available():
            try:
                self.play(self.remote.synthesize(text))
                return
            except Exception as e:
                print(f"(PC での合成に失敗、端末の声で話します: {e})", file=sys.stderr)
        self.pipeline.say(text)

    # --- PC 経由の応答(別スレッド) ----------------------------------

    def _answer_remote(self, text, cancel):
        rcfg = self.cfg["remote"]
        styles = self.remote.emotions()
        feeling = emotion.DEFAULT
        messages = [{"role": "system", "content": self.remote.system_prompt()}]
        messages += self.history[-2 * rcfg.get("max_history", 6):]
        messages.append({"role": "user", "content": text})
        started = time.monotonic()
        spoken = []
        try:
            for sentence in self.remote.chat_sentences(messages):
                if cancel.is_set():
                    break
                tag, sentence = emotion.split(sentence, styles)
                feeling = tag or feeling
                if not sentence.strip():
                    continue  # タグだけの行
                pcm = None
                if self.player:
                    pcm = self.remote.synthesize(sentence, speaker=styles.get(feeling))
                if cancel.is_set():
                    break
                if not spoken:
                    mood = f", {feeling}" if styles else ""
                    print(f"アシスタント(PC, {time.monotonic() - started:.1f}秒{mood}): ", end="")
                print(sentence, end="", flush=True)
                self.show("speaking", feeling)
                if pcm:
                    self.play(pcm)
                spoken.append(sentence)
        except Exception as e:
            if spoken:
                print(f"\n(PC との通信が途中で切れました: {e})", file=sys.stderr)
            else:
                if isinstance(e, RemoteError):
                    self.remote.mark_down()
                print(f"(PC に繋がらないので端末で答えます: {e})", file=sys.stderr)
                self.fallbacks.put(text)
                return
        if spoken:
            print()
            answer = (f"[{feeling}]" if styles else "") + "".join(spoken)
            self.history += [{"role": "user", "content": text},
                             {"role": "assistant", "content": answer}]


def heard(assistant, text):
    """認識できた質問に答え始める。空なら待機に戻る。"""
    if not text:
        print("(聞き取れませんでした)")
        assistant.show("idle")
        return
    print(f"あなた: {text}")
    assistant.show("thinking", text=text)
    assistant.handle(text)


def on_listener_event(assistant, kind, value):
    """録音とボタンの出来事を処理する。"""
    listener = assistant.listener
    if kind == "button" and value == "A":
        if listener.recording:
            listener.finish()  # 話し終わりを待たずに確定
        else:
            print("\n(ボタンが押されました。どうぞ)")
            assistant.listen(button=True)
    elif kind == "button" and value == "C":
        print("\n(ボタンで中止)")
        listener.cancel()
        assistant.interrupt(force=True)
        assistant.show("idle")
    elif kind == "silence":
        print(f"(何も聞こえませんでした: {listener.last})")
        assistant.show("idle")
    elif kind == "audio":
        print(f"(録音: {len(value) / 32000:.1f}秒、{listener.last})")
        assistant.show("thinking")
        text = assistant.recognize(value)
        if text is not None:
            heard(assistant, text)


def run_voice(client, pipeline, assistant, cfg):
    listener = assistant.listener
    how = f"「{cfg['wake_word']}」と呼びかけ" + ("るか、ボタン A を押し" if listener else "")
    print(f"準備完了。{how}てから話してください。(Ctrl+C で終了)")
    while True:
        try:
            assistant.ask_local(assistant.fallbacks.get_nowait())
        except queue.Empty:
            pass
        while listener:
            try:
                on_listener_event(assistant, *listener.events.get_nowait())
            except queue.Empty:
                break
        msg = client.next_event(timeout=0.1 if listener else 0.3)
        assistant.tick()
        if msg is None or report_error(msg):
            continue
        work_id = msg.get("work_id", "")
        if work_id == pipeline.kws:
            if listener and listener.recording:
                continue  # もう聞いている
            print("\n(起動語を検出。どうぞ)")
            assistant.listen()
        elif work_id == pipeline.whisper:
            text = recognized_text(msg)
            if listener and text is not None:
                heard(assistant, text.rstrip("."))
            elif text:
                heard(assistant, text)
        elif work_id == pipeline.llm:
            assistant.show("speaking", emotion.DEFAULT)
            print_llm_delta(msg)


def wait_local_reply(client, pipeline):
    """端末内 LLM の応答が終わるまで読む(テキストモード用)。"""
    while True:
        msg = client.next_event(timeout=60.0)
        if msg is None:
            print("\n(応答がタイムアウトしました)")
            return
        if report_error(msg):
            return
        if msg.get("work_id") == pipeline.llm and print_llm_delta(msg):
            return


def run_text(client, pipeline, assistant):
    print("準備完了。質問を入力してください。(空行か Ctrl+C で終了)")
    while True:
        text = input("あなた: ").strip()
        if not text:
            return
        local = assistant.handle(text)
        assistant.wait()
        if not local:
            try:
                assistant.ask_local(assistant.fallbacks.get_nowait())
                local = True
            except queue.Empty:
                pass
        if local:
            wait_local_reply(client, pipeline)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Module LLM 音声アシスタント")
    parser.add_argument("--config", help="設定ファイル(既定は config.json)")
    parser.add_argument("--host", help="StackFlow のホスト(設定ファイルより優先)")
    parser.add_argument("--text", action="store_true", help="キーボード入力で試す")
    parser.add_argument("--local-only", action="store_true", help="PC を使わず端末内だけで動かす")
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

    # 端末上なら録音は自前で行う(PC での認識とボタンのため)。だめなら従来の繋ぎ方
    listener = Listener.create(cfg.get("listen", {})) if voice else None
    pipeline = Pipeline(client, cfg, voice=voice, capture=listener is not None)
    remote = player = None
    if cfg.get("remote", {}).get("enabled") and not args.local_only:
        relay = Relay.create(cfg.get("relay", {})) if voice else None
        if relay:
            print("中継: 有効(有線で届かないときは、重ねた M5Stack の Wi-Fi を使います)")
        remote = Remote(cfg["remote"], relay)
        player = Player.create()
        if remote.reachable():
            remote.available()  # LLM の準備を裏で始める
            print("PC サーバー: 繋がります(LLM の準備ができるまでは端末内で答えます)")
        else:
            print("PC サーバー: いまは繋がりません(端末内で答えます)")
        if player is None:
            print("(この環境では端末のスピーカーを直接鳴らせないため、PC 経由の応答は文字だけです)")
    face = Face.create(cfg.get("face", {}))
    if face:
        print("顔の表示: 有効(重ねた M5Stack へ状態を送ります)")
    assistant = Assistant(pipeline, cfg, remote, player, face, listener)
    if listener and remote and remote.asr_url:
        print("音声認識: PC(繋がらないときは端末内)")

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
        if listener:
            listener.start()
        if remote and remote.http.relay:
            remote.http.relay.start(pipeline.kws)
        if remote and voice:
            remote.watch()
        if face:
            face.target = pipeline.kws  # ボタンの宛先を本体に知らせる
        assistant.show("idle")
        if voice:
            run_voice(client, pipeline, assistant, cfg)
        else:
            run_text(client, pipeline, assistant)
    except (KeyboardInterrupt, EOFError):
        print("\n終了します。")
    except StackFlowError as e:
        sys.exit(f"StackFlow がエラーを返しました: {e}")
    except (ConnectionError, TimeoutError) as e:
        sys.exit(f"通信エラー: {e}")
    finally:
        assistant.interrupt()
        pipeline.teardown()
        client.close()


if __name__ == "__main__":
    main()
