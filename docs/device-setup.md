# 端末(Module LLM)のセットアップ

M5Stack Module LLM(AX630C)を、音声アシスタントとして動かすまでの手順です。
実機は出荷時の StackFlow 1.3 から始めました。

## 必要なもの

- Module LLM と、付属のデバッグ基板または LLM Mate(USB-C と LAN 端子が付いているもの)
- LAN ケーブルと、DHCP でアドレスを配るルーター
- PC(以下の例は Windows。シリアル端末が使えれば何でもよい)

## 1. シリアルで root シェルに入る

デバッグ基板の USB-C を PC に繋ぐと、USB シリアル(CH340)として認識されます。115200 bps、8N1 で開くと、ログインなしで root のシェルになります。

Windows では、このリポジトリのスクリプトでコマンドを 1 つ実行できます。ポート名はデバイスマネージャーで確認してください。

```powershell
.\tools\serial.ps1 -Port COM5 -Cmd "uname -a"
```

## 2. LAN に繋ぐ

LAN ケーブルは **ルーターかハブ** に挿します。PC に直結すると、アドレスを配る機器がないためインターネットに出られません。

```bash
ip -br addr show eth0        # 192.168.x.x のようなアドレスが付けば成功
ping -c1 repo.llm.m5stack.com
```

## 3. 時計を合わせる

出荷時の時計は 2023 年になっていることがあり、そのままでは apt の署名検証に失敗します。

```bash
date -u -s '2026-01-01 12:00:00'    # 現在の UTC を入れる
```

## 4. コードを端末に置く

端末で直接取得するのが簡単です。

```bash
apt-get update && apt-get install -y git
git clone https://github.com/matsuta28/m5stack-llm-voice-assistant /opt/voice-assistant
```

PC から 1 ファイルずつ送る場合は、シリアル経由の `tools/push.ps1` が使えます(小さいファイル向け)。

```powershell
.\tools\push.ps1 -Port COM5 -Local config.local.json -Remote /opt/voice-assistant/config.local.json
```

## 5. インストール

```bash
bash /opt/voice-assistant/deploy/install.sh
```

このスクリプトが行うこと:

- StackFlow の apt ソースを追加し、本体と各ユニットを現行版に更新する
- 日本語用モデル(`whisper-tiny`、`silero-vad`、`melotts-ja-jp`)を追加する
- `python3-zmq` を入れる(PC から受け取った音声の再生に使う)
- 起動語の感度を上げる(しきい値 0.1、重み 2.0)
- systemd に登録して自動起動にする

## 6. 動作確認

```bash
cd /opt/voice-assistant
python3 tools/check_device.py                 # 導入済みモデルの一覧
systemctl stop assistant                      # 手動で試すときは自動起動を止める
python3 tools/say.py                          # スピーカーから日本語が出る
python3 -m assistant.main --text --reset      # キーボードで質問
systemctl start assistant                     # 音声モード(自動起動)に戻す
journalctl -u assistant -f                    # 会話のログ
```

音声モードでは、英語寄りの発音で「ヘロウ」(hello)と呼びかけてから、日本語で質問します。

## 設定

`config.json` は例示用の値です。自分の環境の値は、同じ場所に `config.local.json` を作って書きます(Git には入りません)。書いた項目だけが上書きされます。

```json
{
  "remote": {
    "enabled": true,
    "llm_url": "http://192.168.0.10:11434",
    "tts_url": "http://192.168.0.10:50021"
  }
}
```

| 項目 | 内容 |
|---|---|
| `wake_word` | 起動語。英語・大文字のみ(日本語の起動語モデルは無い) |
| `max_token_len` | 端末内 LLM の応答の長さ |
| `audio.playVolume` | 端末内の音声合成の音量 |
| `remote.enabled` | PC のサーバーを使うか |
| `remote.speaker` | VOICEVOX の話者 ID |
| `remote.llm_model` | PC の LLM のモデル名 |
| `remote.system_prompt` | PC の LLM の口調と性格。既定はずんだもんの口調(「〜のだ」) |
| `system_prompt` | 端末内 LLM の口調。モデルが小さいので、守られないことがあります |

時刻と日付の答え(「〜時〜分なのだ。」)は LLM を通さない決まった文で、`assistant/main.py` の `local_answer` にあります。

## つまずいた点

- **起動制限時間が 5 秒**: この端末の systemd は既定の起動制限時間が 5 秒で、サービスの `ExecStartPre` に待ち時間を入れると失敗します。`deploy/assistant.service` では `TimeoutStartSec=120` を指定しています。
- **起動語が反応しない**: 既定の感度では、日本語話者の「ハロー」にほぼ反応しませんでした。`tools/kws_sensitivity.py` で調整できます(`--restore` で元に戻す)。
- **メモリ**: システム用メモリは約 1GB です。全ユニットを読み込んだ状態で、利用可能な空きは約 500MB でした。
- **タイムゾーン**: 端末全体は中国時間のままにして、サービスだけ `TZ=Asia/Tokyo` で動かしています。
- **Windows の `python3`**: Microsoft Store のスタブが起動して何も実行されないことがあります。`python` を使ってください。
