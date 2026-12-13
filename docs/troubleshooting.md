# 困ったとき

症状ごとに、どこで止まっているかを切り分ける手順です。コマンドは端末の root シェルで、`/opt/voice-assistant` から実行します。

## 音が出ない

```bash
systemctl stop assistant
python3 tools/say.py --volume 1.0 --repeat 5
```

- 聞こえる → スピーカーは正常。`config.json` の `audio.playVolume` を上げる。
- 聞こえない → `python3 tools/check_device.py` で `melotts-ja-jp` が一覧にあるか確認する。あるのに鳴らなければ、スピーカーの配線を疑う。

## 起動語に反応しない

まず、マイクが声を拾っているかを確かめます。StackFlow がマイクを使っていると録音できないので、先に止めます。

```bash
systemctl stop assistant
python3 -c "from assistant.stackflow import StackFlow; StackFlow().reset()"
timeout -s INT 15 /opt/usr/bin/tinycap /tmp/mic.wav -D 0 -d 0 -c 2 -r 16000 -b 16   # この間に話す
python3 tools/mic_level.py /tmp/mic.wav
```

- 話した区間で音量が上がっている → マイクは正常。感度を上げる。

  ```bash
  python3 tools/kws_sensitivity.py            # 現在値
  python3 tools/kws_sensitivity.py 0.1 2.0    # しきい値を下げ、重みを上げる
  systemctl restart assistant
  ```

- 上がっていない → マイクか配線の問題。

発音は、日本語の「ハロー」より、英語寄りの「ヘロウ」のほうが通ります。

M5Stack 本体を重ねているなら、ボタン A で起動語なしに聞き取りを始められます([face-setup.md](face-setup.md))。

## 聞き間違いが多い

- ログに `(PC で認識: …)` と出ているか確かめます。出ていなければ端末内の小さいモデル(whisper-tiny)で認識しています。`config.local.json` の `remote.asr_url` と、端末から `curl -s --max-time 3 http://<PCのIP>:50022/health` が返るかを確認します。
- 話の途中で切られる → `listen.silence` を長くします。
- いつまでも録音が終わらない(周りがうるさい)→ `listen.level` を上げます。
- 固有名詞が聞き取られない → PC 側の `ASR_PROMPT` に書きます([server-setup.md](server-setup.md) の「音声認識を変える」)。

## 勝手に反応する

感度を上げすぎています。しきい値を 0.1 と 0.25(既定)の間で上げてください。

## PC のサーバーに繋がらない

ログに「PC サーバー: いまは繋がりません」と出る場合です。端末から順に確かめます。

```bash
curl -s --max-time 3 http://<PCのIP>:50021/version     # VOICEVOX
curl -s --max-time 3 http://<PCのIP>:11434/api/version # Ollama
curl -s --max-time 3 http://<PCのIP>:50022/health      # 音声認識
```

- どちらも返らない → PC 側でコンテナが動いているか(`docker compose ps`)、ファイアウォールの規則があるか、規則の送信元 IP が端末の現在のアドレスと一致しているかを確認する。
- PC 上の `curl localhost:50021/version` は返るのに端末からは返らない → ネットワークの開放([server-setup.md](server-setup.md) の「LAN からのアクセスを許可する」)ができていない。
- 繋がらない間も、端末内のモデルで応答は続きます。30 秒ごとに再接続を試みます。

## 応答が遅い

ログの「アシスタント(PC, 1.2秒)」は、質問を受けてから最初の文を再生し始めるまでの時間です。

- 最初の 1 回だけ遅い → LLM のモデル読み込みです。2 回目以降は速くなります。
- 毎回遅い → PC で `nvidia-smi` を実行し、Ollama が GPU を使っているか確認する。

### 無線(Wi-Fi の中継)のときだけ遅い

声が出るまでが有線より 1 秒以上遅いときは、本体(Basic)と Wi-Fi の親機の間で送り直しが多発していることがあります。本体が電源断や書き込みで急に再起動すると、親機が前の接続の取り決めを持ち続け、同じデータを何度も送り直すためです(1400 バイトの ping の往復が 20 ミリ秒を超えるのが目印です)。

本体は起動のたびに、いったん正式に切断してから繋ぎ直すようにしてあります。それでも遅いときは、本体の電源を入れ直すか、親機を再起動してください。

## 前回の実行が残っている

異常終了すると、StackFlow のユニットが残ってメモリを占有します。`--reset` を付けて起動すると片付けます(自動起動のサービスは毎回 `--reset` を付けています)。

## 話している途中で「ヘロウ」と割り込めない

Module LLM では、声による割り込みはできません。設定では直せないことを実機で確認しています。

- マイクとスピーカーが隣り合っていて、スピーカーの音がマイクにほぼ最大音量で入ります。再生の音量を 10 分の 1 にしても、マイクに入る音量は半分にしかなりませんでした(元の音量では振り切れている)。利用者の声は、その 10 分の 1 以下の大きさです。
- StackFlow の設定にはエコー除去(`aistVqeAttr.stAecCfg.enAecMode`)がありますが、オンでもオフでも結果は同じでした。エコー除去に必要な参照信号のチャンネルが無音で、機能していません。

`tools/cap_probe.py` で同じ測定ができます。アシスタントが動いている状態で実行すると、テスト音を鳴らしている間のマイク入力を表示します。

```bash
python3 tools/cap_probe.py
```

応答が終わってから呼びかけるか、応答を短くする(`remote.max_tokens` を下げる、`remote.system_prompt` で 1〜2 文に制限する)ことで対処してください。
