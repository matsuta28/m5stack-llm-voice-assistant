# LLM630 Compute Kit オフライン音声アシスタント

M5Stack LLM630 Compute Kit の StackFlow を Python から組み立てて、クラウドなしで日本語会話する音声アシスタントです。
標準ライブラリだけで動きます(Python 3.8 以上)。

```
マイク → kws(起動語) → vad → whisper(日本語) →[Python]→ llm → melotts(日本語) → スピーカー
```

「HELLO」と呼びかけてから日本語で話すと、認識結果を Python が受け取り、LLM に渡します。
LLM の出力は音声合成に直結していて、そのまま読み上げられます。
時刻と日付の質問だけは LLM を通さず Python が答えます([assistant/main.py](assistant/main.py) の `local_answer`)。

## 状態

- 実機は **Module LLM**(AX630C、システム用メモリ 1GB)。StackFlow を 1.3 から現行版(lib-llm 1.10)へ更新し、whisper-tiny・silero-vad・melotts-ja-jp を追加済み。
- 実機で確認済み: テキストモードで日本語の応答が返ること、音声モードで全ユニット(kws / vad / whisper / llm / melotts)が読み込めること。
- 音声での会話も実機で確認済み(起動語 → 日本語の質問 → 日本語音声で応答)。
- 起動語は既定の感度では反応しなかったため、[tools/kws_sensitivity.py](tools/kws_sensitivity.py) でしきい値 0.1・重み 2.0 に変更してある。英語寄りの発音(ヘロウ)で呼びかける。
- スピーカー確認は [tools/say.py](tools/say.py)、マイク確認は [tools/mic_level.py](tools/mic_level.py)、端末へのファイル転送は [tools/push.ps1](tools/push.ps1)。
- コードは端末の `/opt/voice-assistant` に転送済み。自動起動(systemd)はまだ有効にしていない。
- 端末の時計は再起動で戻る可能性がある。端末上で動かすと時刻の応答がずれるので、その場合は NTP を設定する。
- PC から端末を操作するには、シリアル経由の [tools/serial.ps1](tools/serial.ps1) か、LAN 越しの `--host <端末のIP>` を使う。

## 必要なもの

- LLM630 Compute Kit(マイクとスピーカーを 5 ピンの音声端子に接続)
- 端末へのログイン手段(USB-C の ADB、または SSH)

## 1. 端末の準備(LLM630 上で実行)

```bash
wget -qO /etc/apt/keyrings/StackFlow.gpg https://repo.llm.m5stack.com/m5stack-apt-repo/key/StackFlow.gpg
echo 'deb [arch=arm64 signed-by=/etc/apt/keyrings/StackFlow.gpg] https://repo.llm.m5stack.com/m5stack-apt-repo jammy ax630c' > /etc/apt/sources.list.d/StackFlow.list
apt update
apt install lib-llm llm-sys llm-audio llm-kws llm-vad llm-whisper llm-llm llm-melotts
apt install llm-model-whisper-tiny llm-model-melotts-ja-jp llm-model-qwen2.5-0.5b-prefill-20e
```

起動語と VAD のモデルは `apt list | grep llm-model` で名前を確認して入れてください。

## 2. 転送

PC からこのフォルダーごと `/opt/voice-assistant` にコピーします。

```powershell
scp -r assistant tools deploy config.json root@<端末のIP>:/opt/voice-assistant/
```

## 3. 段階的に動かす

```bash
cd /opt/voice-assistant
python3 tools/check_device.py          # ① 疎通と導入済みモデルの一覧
python3 -m assistant.main --text       # ② キーボードで質問 → 文字と音声で応答
python3 -m assistant.main              # ③ 音声で会話
```

PC から LAN 越しに動かすこともできます(音は端末側で鳴ります)。

```powershell
python -m assistant.main --host <端末のIP> --text
```

前回の実行が異常終了してユニットが残っているときは `--reset` を付けます。

## 4. 自動起動

```bash
cp deploy/assistant.service /etc/systemd/system/
systemctl enable --now assistant
journalctl -u assistant -f
```

## 設定([config.json](config.json))

| 項目 | 内容 |
|---|---|
| `wake_word` | 起動語。英語・大文字のみ(日本語の起動語モデルは無い) |
| `llm_model` ほか | `check_device.py` の一覧に出る名前を指定 |
| `max_token_len` | 応答の長さ。小さいほど速く短い |
| `system_prompt` | LLM への指示 |
| `audio` | 録音・再生デバイス番号と音量 |

## 実機で確かめること

1. **モデル名**: `check_device.py` の一覧と `config.json` の名前が一致するか。起動時に不足モデルの警告が出ます。
2. **音声デバイス番号**: `audio` の `capcard` / `playcard` などは Module LLM の既定値です。LLM630 で音が出ない・拾えない場合は `arecord -l` / `aplay -l` で番号を確認します。
3. **whisper の出力形式**: 認識結果は `asr.utf-8`(文字列)を想定しています。違う形で届いた場合は `main.py` の `recognized_text` を合わせます。
4. **メモリ**: whisper + LLM + melotts を同時に載せます。setup でメモリ不足のエラーが出たら、`max_token_len` を下げるか、より小さい LLM モデルにします。

## 実機なしで試す

```powershell
python tools/mock_stackflow.py
```

```powershell
python -m assistant.main --text
```

## 次の拡張

- Core2 / Basic を子機にして、状態(待機・聞き取り中・発話中)と字幕を表示する。Core2 のタッチを起動語の代わりにすれば、日本語だけで操作できる。
- `local_answer` にタイマーや天気(センサー値)などの定型応答を足す。
