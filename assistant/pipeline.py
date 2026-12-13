"""音声アシスタント用のユニットを組み立てる。

  マイク → kws →(Python が録音)→ whisper →(Python)→ llm → melotts → スピーカー

録音は Python(listener.py)が行い、PC の認識サーバーか、端末の whisper に渡す。
端末の外から動かすときなど録音できない環境では、従来どおり kws → vad → whisper を
StackFlow の中で繋ぐ(capture=False)。
whisper の結果は Python が受け取り、LLM に渡すか自前で答えるかを決める。
LLM の出力は melotts に直結しているので、そのまま読み上げられる。
"""

import base64

# モデル名 → 足りないときに案内する apt パッケージ名
PACKAGE_HINTS = {
    "whisper-tiny": "llm-model-whisper-tiny",
    "melotts-ja-jp": "llm-model-melotts-ja-jp",
    "qwen2.5-0.5B-prefill-20e": "llm-model-qwen2.5-0.5b-prefill-20e",
}


def missing_models(client, cfg, voice=True):
    """設定にあるのに端末に入っていないモデル名を返す。"""
    installed = set()
    for entry in client.models():
        name = entry.get("mode") or entry.get("model")
        if name:
            installed.add(name)
    if not installed:
        return []  # 一覧が取れない場合は判定しない
    wanted = [cfg["llm_model"], cfg["tts_model"]]
    if voice:
        wanted += [cfg["kws_model"], cfg["vad_model"], cfg["asr_model"]]
    return [m for m in wanted if m not in installed]


class Pipeline:
    def __init__(self, client, cfg, voice=True, capture=False):
        self.client = client
        self.cfg = cfg
        self.voice = voice
        self.capture = capture  # True なら録音は Python 側。whisper には音声を直接渡す
        self.kws = self.vad = self.whisper = self.llm = self.tts = None
        self._created = []

    def _setup(self, unit, data):
        work_id = self.client.setup(unit, data)
        self._created.append(work_id)
        return work_id

    def build(self, log=print):
        cfg = self.cfg
        log("audio を設定中…")
        self.client.request("audio", "setup", "audio.setup", cfg["audio"])

        if self.voice:
            log(f"起動語 {cfg['wake_word']!r} を設定中…")
            self.kws = self._setup("kws", {
                "model": cfg["kws_model"],
                "response_format": "kws.bool",
                "input": "sys.pcm",
                "enoutput": True,
                "kws": cfg["wake_word"],
            })
            if self.capture:
                whisper_input = ["whisper.base64"]
            else:
                self.vad = self._setup("vad", {
                    "model": cfg["vad_model"],
                    "response_format": "vad.bool",
                    "input": ["sys.pcm", self.kws],
                    "enoutput": False,
                })
                whisper_input = ["sys.pcm", self.kws, self.vad]
            log("音声認識(whisper)を読み込み中…")
            self.whisper = self._setup("whisper", {
                "model": cfg["asr_model"],
                "response_format": "asr.utf-8",
                "input": whisper_input,
                "language": cfg["language"],
                "enoutput": True,
            })

        log("LLM を読み込み中…")
        # kws を繋ぐと、起動語で前の応答を打ち切れる
        llm_input = ["llm.utf-8"] + ([self.kws] if self.kws else [])
        self.llm = self._setup("llm", {
            "model": cfg["llm_model"],
            "response_format": "llm.utf-8.stream",
            "input": llm_input,
            "enoutput": True,
            "max_token_len": cfg["max_token_len"],
            "prompt": cfg["system_prompt"],
        })

        log("音声合成(melotts)を読み込み中…")
        tts_input = ["tts.utf-8.stream", self.llm] + ([self.kws] if self.kws else [])
        self.tts = self._setup("melotts", {
            "model": cfg["tts_model"],
            "response_format": "sys.pcm",
            "input": tts_input,
            "enoutput": False,
        })

    def ask(self, text):
        """LLM に質問を送る。応答はイベントとして流れてくる。"""
        return self.client.send(self.llm, "inference", "llm.utf-8", text)

    def transcribe(self, pcm):
        """録音(16kHz・16bit・モノラル)を端末の whisper に渡す。結果はイベントで届く。"""
        return self.client.send(
            self.whisper, "inference", "whisper.base64", base64.b64encode(pcm).decode("ascii"))

    def say(self, text):
        """LLM を通さずに直接しゃべらせる。"""
        return self.client.send(
            self.tts, "inference", "melotts.utf-8.stream",
            {"delta": text, "index": 0, "finish": True},
        )

    def teardown(self):
        for work_id in reversed(self._created):
            self.client.exit(work_id)
        self._created.clear()
