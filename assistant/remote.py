"""PC 側のサーバー(Ollama、VOICEVOX、音声認識)を呼ぶクライアント。標準ライブラリのみ。

端末からは「録音した 1 発話」と「質問のテキスト」を送り、「認識結果」「応答の文」
「合成済みの音声」を受け取る。
"""

import io
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave

from . import emotion
from .net import Http

SENTENCE_END = "\u3002\uff01\uff1f!?\n"  # 。！？!? と改行
RETRY_AFTER = 30.0  # 繋がらなかったら、この秒数は試さずに端末内モデルを使う


class RemoteError(RuntimeError):
    pass


def split_sentences(chunks):
    """文字列の断片を受け取り、文が完成するたびに 1 文ずつ返す。"""
    buf = ""
    for chunk in chunks:
        buf += chunk
        while True:
            cut = next((i for i, ch in enumerate(buf) if ch in SENTENCE_END), -1)
            if cut < 0:
                break
            sentence, buf = buf[:cut + 1].strip(), buf[cut + 1:]
            if sentence:
                yield sentence
    if buf.strip():
        yield buf.strip()


class Remote:
    def __init__(self, cfg, relay=None):
        self.cfg = cfg
        self.http = Http(relay)  # 有線で届かなければ、本体の Wi-Fi(中継)を使う
        self.enabled = bool(cfg.get("enabled"))
        self.llm_url = cfg["llm_url"].rstrip("/")
        self.tts_url = cfg["tts_url"].rstrip("/")
        self.asr_url = (cfg.get("asr_url") or "").rstrip("/")
        self.timeout = cfg.get("timeout", 30)
        self._asr_down_until = 0.0
        self._asr_ok_until = 0.0
        self._down_until = 0.0
        self._warm = False      # LLM が読み込み済みで、すぐ答えられる状態か
        self._warming = False
        if relay is not None:
            relay.on_ready = self._link_up

    def _open(self, req, timeout=30):
        """urllib の Request か URL を受け取り、応答を返す(urlopen の代わり)。"""
        if isinstance(req, str):
            req = urllib.request.Request(req)
        relay = self.http.relay
        if relay is not None and relay.ready():
            timeout = max(timeout, 4.0)  # 中継は往復に時間がかかる
        return self.http.request(req.get_method(), req.full_url, data=req.data,
                                 headers=dict(req.header_items()), timeout=timeout)

    # --- 疎通 ---------------------------------------------------------

    def reachable(self):
        """PC のサーバーに届くか(LLM の準備ができているかは問わない)。"""
        if not self.enabled or time.monotonic() < self._down_until:
            return False
        try:
            for url in (self.llm_url + "/api/version", self.tts_url + "/version"):
                self._open(url, timeout=1.5).read()
            return True
        except (OSError, urllib.error.URLError):
            self.mark_down()
            return False

    def available(self):
        """PC ですぐ答えられるか。

        届くだけでは True にしない。LLM は読み込み直後の 1 回目が数十秒かかるので、
        裏で準備(warm_up)を済ませてから True を返す。それまでは端末内モデルが答える。
        """
        if not self.reachable():
            return False
        if not self._warm and not self._warming:
            self._warming = True
            threading.Thread(target=self.warm_up, daemon=True).start()
        return self._warm

    def _link_up(self):
        """中継が使えるようになった。繋がらなかった記録を消し、LLM の準備を始める。"""
        self._down_until = 0.0
        self._asr_down_until = 0.0
        if self.available():
            return
        if self._warming:
            print("(PC サーバーに繋がりました。LLM を準備中です)", flush=True)

    def ready(self):
        """いま PC の LLM と声で答えられる見込みか(通信はしない)。"""
        return self.enabled and self._warm and time.monotonic() >= self._down_until

    def watch(self, every=20.0):
        """裏で定期的に PC の様子を見る。落ちたら気づき、戻ったら準備をやり直す。"""
        def loop():
            while True:
                time.sleep(every)
                try:
                    self.available()
                except Exception:
                    pass
        threading.Thread(target=loop, daemon=True).start()

    def mark_down(self):
        self._warm = False
        self._down_until = time.monotonic() + RETRY_AFTER

    # --- 音声認識(faster-whisper) ------------------------------------

    def asr_available(self):
        """PC の音声認識が使えるか。しばらく使っていなければ、短い時間で確かめ直す。"""
        now = time.monotonic()
        if not (self.enabled and self.asr_url) or now < self._asr_down_until:
            return False
        if now >= self._asr_ok_until:
            try:
                self._open(self.asr_url + "/health", timeout=1.5).read()
            except (OSError, urllib.error.URLError):
                self._asr_down_until = now + RETRY_AFTER
                return False
            self._asr_ok_until = now + 60.0
        return True

    def transcribe(self, pcm, rate=16000, language="ja"):
        """16bit モノラルの PCM を PC で文字にする。失敗したら RemoteError。"""
        body = io.BytesIO()
        with wave.open(body, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        req = urllib.request.Request(
            f"{self.asr_url}/transcribe?language={urllib.parse.quote(language)}",
            data=body.getvalue(), headers={"Content-Type": "audio/wav"})
        try:
            with self._open(req, timeout=self.cfg.get("asr_timeout", 10)) as resp:
                text = json.loads(resp.read()).get("text", "").strip()
            self._asr_ok_until = time.monotonic() + 60.0
            return text
        except (OSError, urllib.error.URLError, ValueError) as e:
            self._asr_down_until = time.monotonic() + RETRY_AFTER
            raise RemoteError(f"ASR: {e}") from e

    # --- LLM(Ollama) -------------------------------------------------

    def warm_up(self):
        """LLM を読み込ませ、短い応答を 1 回させる(本番の 1 回目を速くするため)。"""
        body = json.dumps({
            "model": self.cfg["llm_model"],
            "messages": [{"role": "system", "content": self.system_prompt()},
                         {"role": "user", "content": "こんにちは"}],
            "stream": False,
            "keep_alive": -1,
            "options": {"num_predict": 8},
        }).encode("utf-8")
        req = urllib.request.Request(
            self.llm_url + "/api/chat", data=body,
            headers={"Content-Type": "application/json"})
        try:
            started = time.monotonic()
            self._open(req, timeout=300).read()
            self._warm = True
            print(f"(PC の LLM の準備ができました: {time.monotonic() - started:.0f}秒)", flush=True)
        except (OSError, urllib.error.URLError):
            self.mark_down()
        finally:
            self._warming = False
        return self._warm

    def emotions(self):
        """感情タグ名 → VOICEVOX のスタイル ID。空なら感情の切り替えをしない。"""
        return self.cfg.get("emotions") or {}

    def system_prompt(self):
        suffix = emotion.prompt_suffix(list(self.emotions()))
        return self.cfg.get("system_prompt", "") + suffix

    def chat_chunks(self, messages):
        body = json.dumps({
            "model": self.cfg["llm_model"],
            "messages": messages,
            "stream": True,
            "keep_alive": -1,
            "options": {"num_predict": self.cfg.get("max_tokens", 200)},
        }).encode("utf-8")
        req = urllib.request.Request(
            self.llm_url + "/api/chat", data=body,
            headers={"Content-Type": "application/json"})
        try:
            with self._open(req, timeout=self.timeout) as resp:
                for line in resp:
                    if not line.strip():
                        continue
                    msg = json.loads(line)
                    if msg.get("error"):
                        raise RemoteError(msg["error"])
                    yield msg.get("message", {}).get("content", "")
                    if msg.get("done"):
                        return
        except (OSError, urllib.error.URLError, ValueError) as e:
            raise RemoteError(f"LLM: {e}") from e

    def chat_sentences(self, messages):
        """応答を 1 文ずつ返す(全文を待たずに読み上げを始めるため)。"""
        return split_sentences(self.chat_chunks(messages))

    # --- 音声合成(VOICEVOX) ------------------------------------------

    def synthesize(self, text, rate=16000, speaker=None):
        """text を合成し、16bit モノラルの PCM(ヘッダーなし)を返す。

        speaker は VOICEVOX のスタイル ID。省略すると設定の speaker。
        """
        if speaker is None:
            speaker = self.cfg.get("speaker", 3)
        query = urllib.parse.urlencode({"text": text, "speaker": speaker})
        try:
            req = urllib.request.Request(f"{self.tts_url}/audio_query?{query}", method="POST")
            with self._open(req, timeout=self.timeout) as resp:
                audio_query = json.loads(resp.read())
            audio_query["outputSamplingRate"] = rate
            audio_query["outputStereo"] = False
            audio_query["speedScale"] = self.cfg.get("speed", 1.0)
            audio_query["volumeScale"] = self.cfg.get("volume", 1.0)
            req = urllib.request.Request(
                f"{self.tts_url}/synthesis?speaker={speaker}",
                data=json.dumps(audio_query).encode("utf-8"),
                headers={"Content-Type": "application/json"})
            with self._open(req, timeout=self.timeout) as resp:
                wav = resp.read()
            with wave.open(io.BytesIO(wav)) as w:
                return w.readframes(w.getnframes())
        except (OSError, urllib.error.URLError, ValueError, wave.Error) as e:
            raise RemoteError(f"TTS: {e}") from e
