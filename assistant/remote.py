"""PC 側のサーバー(Ollama と VOICEVOX)を呼ぶクライアント。標準ライブラリのみ。

端末からは「質問のテキスト」を送り、「応答の文」と「合成済みの音声」を受け取る。
"""

import io
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import wave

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
    def __init__(self, cfg):
        self.cfg = cfg
        self.enabled = bool(cfg.get("enabled"))
        self.llm_url = cfg["llm_url"].rstrip("/")
        self.tts_url = cfg["tts_url"].rstrip("/")
        self.timeout = cfg.get("timeout", 30)
        self._down_until = 0.0

    # --- 疎通 ---------------------------------------------------------

    def available(self):
        """PC に繋がるか。繋がらなかった直後はしばらく False を返す。"""
        if not self.enabled or time.monotonic() < self._down_until:
            return False
        try:
            for url in (self.llm_url + "/api/version", self.tts_url + "/version"):
                urllib.request.urlopen(url, timeout=1.5).read()
            return True
        except (OSError, urllib.error.URLError):
            self.mark_down()
            return False

    def mark_down(self):
        self._down_until = time.monotonic() + RETRY_AFTER

    # --- LLM(Ollama) -------------------------------------------------

    def warm_up(self):
        """LLM のモデルを先に読み込ませる(初回の質問で待たされないように)。"""
        body = json.dumps({"model": self.cfg["llm_model"], "keep_alive": -1}).encode("utf-8")
        req = urllib.request.Request(
            self.llm_url + "/api/generate", data=body,
            headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=300).read()
            return True
        except (OSError, urllib.error.URLError):
            return False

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
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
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

    def synthesize(self, text, rate=16000):
        """text を合成し、16bit モノラルの PCM(ヘッダーなし)を返す。"""
        speaker = self.cfg.get("speaker", 3)
        query = urllib.parse.urlencode({"text": text, "speaker": speaker})
        try:
            req = urllib.request.Request(f"{self.tts_url}/audio_query?{query}", method="POST")
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                audio_query = json.loads(resp.read())
            audio_query["outputSamplingRate"] = rate
            audio_query["outputStereo"] = False
            audio_query["speedScale"] = self.cfg.get("speed", 1.0)
            audio_query["volumeScale"] = self.cfg.get("volume", 1.0)
            req = urllib.request.Request(
                f"{self.tts_url}/synthesis?speaker={speaker}",
                data=json.dumps(audio_query).encode("utf-8"),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                wav = resp.read()
            with wave.open(io.BytesIO(wav)) as w:
                return w.readframes(w.getnframes())
        except (OSError, urllib.error.URLError, ValueError, wave.Error) as e:
            raise RemoteError(f"TTS: {e}") from e
