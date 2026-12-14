# M5Stack Module LLM 音声アシスタント

M5Stack の Module LLM(AX630C)を使った、日本語の音声アシスタントです。
端末単体でもオフラインで動き、LAN 上の PC があれば、賢い LLM と VOICEVOX の声に切り替わります。

「ヘロウ」と呼びかけるか、重ねた M5Stack 本体のボタンを押してから、日本語で質問します。

## 分担

| 役割 | 担当 |
|---|---|
| 起動語の検出、発話の録音 | 端末 |
| 時刻・日付などの即答 | 端末 |
| 音声認識(whisper large-v3-turbo など) | PC(faster-whisper) |
| LLM(gemma3:12b など) | PC(Ollama) |
| 音声合成 | PC(VOICEVOX) |
| 再生 | 端末 |
| PC に繋がらないときの音声認識、LLM、音声合成(whisper-tiny、Qwen2.5-0.5B、MeloTTS) | 端末 |

```
[端末] 起動語かボタン → 1 発話を録音
   ├─ PC に繋がる      → [PC] 音声認識 ─┐
   └─ PC に繋がらない  → [端末] 音声認識 ┴→ テキスト
        ├─ 時刻など         → 端末が即答
        ├─ PC に繋がる      → [PC] LLM → 1 文ごとに VOICEVOX → [端末] 再生
        └─ PC に繋がらない  → [端末] LLM → MeloTTS
```

LAN を流れるのは、起動語かボタンのあとに録音した 1 発話、質問のテキスト、合成済みの音声です。
それ以外のマイクの音は端末から出ません。PC の音声認識を使わない設定(`remote.asr_url` を空にする)なら、音声は一切出ません。
PC が落ちていても、端末内のモデルで応答は続きます。

## 必要なもの

- M5Stack Module LLM と、付属のデバッグ基板または LLM Mate
- LAN とルーター(セットアップ後は、M5Stack Basic を重ねれば無線でも使えます)(初回のセットアップでインターネット接続が必要)
- (任意)NVIDIA の GPU を積んだ PC。Windows + WSL2、または Linux

## セットアップ

1. [端末のセットアップ](docs/device-setup.md): StackFlow の更新、日本語モデルの導入、自動起動。ここまでで端末単体のアシスタントが動きます。
2. [PC 側サーバーのセットアップ](docs/server-setup.md): Docker で Ollama、VOICEVOX、音声認識を起動し、端末から繋ぎます。Windows では、アプリ 1 つ(`VoiceAssistantServer.exe`)を実行するだけです。
3. [表情を付ける](docs/face-setup.md)(任意): 答えの内容で声のスタイルを変え、重ねた M5Stack Basic の画面に顔を出します。ボタンで聞き取りを始められます。
4. [無線で使う](docs/wifi-setup.md)(任意): 重ねた M5Stack Basic の Wi-Fi を中継にして、LAN ケーブルなしで PC と通信します。
5. うまくいかないときは [困ったとき](docs/troubleshooting.md)。

## 実機なしで試す

Python 3.8 以上があれば、模擬サーバーで動きを確かめられます(標準ライブラリのみ)。

```bash
python tools/mock_stackflow.py &
python -m assistant.main --text
```

## 構成

| パス | 内容 |
|---|---|
| `assistant/main.py` | 本体。答え方の選択、打ち切り、フォールバック |
| `assistant/stackflow.py` | StackFlow の TCP JSON API クライアント |
| `assistant/pipeline.py` | 端末内ユニット(kws / whisper / llm / melotts)の組み立て |
| `assistant/listener.py` | マイクの音から 1 発話を切り出す。本体のボタンも受け取る |
| `assistant/remote.py` | PC の音声認識、Ollama、VOICEVOX を呼ぶクライアント |
| `assistant/net.py` | PC への HTTP 通信。有線で届かなければ中継を使う |
| `assistant/relay.py` | 重ねた M5Stack の Wi-Fi を借りて TCP 通信する(中継) |
| `assistant/player.py` | 端末のスピーカーで PCM を再生 |
| `assistant/emotion.py` | 応答の感情タグ(声のスタイルと顔の表情を選ぶ) |
| `assistant/face.py` | 重ねた M5Stack へ状態、感情、聞き取った言葉、口の動きを送る |
| `m5stack-face/` | 重ねた M5Stack 本体(Basic)で顔を表示し、ボタンを送るプログラム |
| `config.json` | 設定(例示用)。自分の値は `config.local.json` に書く |
| `deploy/` | 端末のインストールスクリプトと systemd ユニット |
| `server/` | PC 側の `docker-compose.yml`、音声認識サーバー(`asr/`)、セットアップスクリプト、Windows 用のアプリ(`app/`。セットアップと、タスクトレイからのオンオフ) |
| `tools/` | 確認用ツール(スピーカー、マイク、起動語の感度、模擬サーバー、シリアル転送) |

## 確認できていること

| 項目 | 状態 |
|---|---|
| 端末単体での日本語会話(起動語 → 認識 → LLM → 音声) | 実機で確認 |
| 電源投入時の自動起動 | 実機で確認 |
| PC の LLM と VOICEVOX を使った応答(最初の文まで 0.5〜0.7 秒) | 実機で確認 |
| PC で合成した音声を端末のスピーカーで再生 | 実機で確認 |
| PC に繋がらないときのフォールバック | 実機で確認(LLM の時間切れ時) |
| 答えの内容に合わせた声のスタイル切り替え | 実機で確認(ログ上。happy / sad が選ばれ、再生された) |
| M5Stack Basic での顔の表示 | 書き込みまで確認。重ねての表示は**未確認** |
| PC での音声認識(large-v3-turbo) | 合成音声で確認。端末のマイクで話しての確認は**未確認** |
| ボタンでの聞き取り開始 | 端末側は模擬の合図で確認。本体のボタンを押しての確認は**未確認** |
| M5Stack Basic の Wi-Fi を中継にした無線での通信 | 実機で確認(テスト音声で認識・LLM・音声合成。声での会話は**未確認**) |
| 応答の途中で、声による割り込み | **できない**(下の制約を参照) |

## 制約

- 起動語は英語と中国語のモデルしかありません。日本語の起動語は使えません。
- 話している途中で「ヘロウ」と割り込むことはできません。スピーカーの音がマイクを振り切らせ、エコー除去も機能しないためです([測定結果](docs/troubleshooting.md))。
- 端末内の LLM は 0.5B 級で、知識は当てになりません。
- `assistant/player.py` は StackFlow の公開されていない内部 RPC を使っています。StackFlow の更新で動かなくなる可能性があります。
- Ollama、VOICEVOX、音声認識サーバーには認証がありません。LAN の外には公開しないでください。

## ライセンスとクレジット

コードは MIT ライセンスです。
VOICEVOX の音声を使ったものを公開する場合は、キャラクターごとの利用規約に従い、「VOICEVOX:ずんだもん」のようなクレジットを表記してください。
