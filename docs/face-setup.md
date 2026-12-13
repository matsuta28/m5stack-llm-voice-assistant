# 表情とボタンを付ける

答えの内容に合わせて、声と顔の両方に感情を出せます。声だけなら追加の機材は要りません。

## 声の感情(PC サーバーを使う構成のみ)

PC の LLM が、答えの先頭に `[happy]` のようなタグを付けます。タグは読み上げず、VOICEVOX のスタイルを選ぶのに使います。

`config.json` の `remote.emotions` が、タグ名とスタイル ID の対応です。既定はずんだもん用です。

| タグ | 意味 | 既定のスタイル |
|---|---|---|
| `normal` | ふつう | 3(ノーマル) |
| `happy` | うれしい、楽しい | 1(あまあま) |
| `angry` | 怒り、不満 | 7(ツンツン) |
| `sad` | 悲しい、残念 | 76(なみだめ) |
| `whisper` | ないしょ話 | 22(ささやき) |

- 別のキャラクターにするときは、そのキャラクターのスタイル ID に書き換えます。ID の一覧は `http://<PCのアドレス>:50021/speakers` で見られます。スタイルが 1 つしか無いキャラクターは、全部同じ ID にします。
- 感情の切り替えをやめるには、`config.local.json` で `"emotions": {}` にします。声は `remote.speaker` に固定されます。
- 端末内の声(PC に繋がらないときの MeloTTS)には、感情はありません。

ログには、選ばれた感情が出ます。

```
アシスタント(PC, 0.5秒, happy): それは、おめでとうございます!
```

## 顔の表示(M5Stack Basic を重ねる)

Module LLM に M5Stack 本体を重ねると、本体の画面に顔を出せます。Basic v2.7 向けに作っています。Core2 用の設定も入れてありますが、ビルドできることしか確認していません。

| アシスタントの状態 | 顔 |
|---|---|
| 待機 | ふつうの顔。5 分話しかけないと眠そうになる |
| 起動語かボタンに反応した | 吹き出し「きいてるよ」 |
| 答えを考えている | 首をかしげた顔、吹き出し「かんがえちゅう」 |
| 話している | 感情に合わせた顔(喜・怒・哀)で口を動かす |

### 仕組み

アシスタントが状態と感情を 1 行の JSON にして、Module LLM の UART(重ねた本体と繋がっている線)へ流します。

```json
{"face":{"state":"speaking","emotion":"happy","to":"kws.1000"}}
```

本体側のプログラムは、これを読んで顔を変えます。ボタンが押されたら、同じ線で合図を送り返します。Wi-Fi は使いません。

### ボタン

| ボタン | 動作 |
|---|---|
| A(左) | 聞き取りを始める。起動語を言う必要はありません。話している途中なら止めて聞きます。聞き取り中にもう一度押すと、そこで確定します |
| B(中) | なし |
| C(右) | 中止。聞き取りも読み上げも止めます |

アシスタントの起動が終わるまでは、押すと吹き出しに「じゅんびちゅう」と出ます。

### 1. 本体にプログラムを書き込む

PC に [PlatformIO](https://platformio.org/) を入れ、本体を USB で PC に繋いで書き込みます。

```bash
pip install platformio
cd m5stack-face
pio run -e basic -t upload     # Basic / Gray の場合
pio run -e core2 -t upload     # Core2 の場合
```

初回のビルドは、ESP32 用のツール一式(数百 MB)を取得するので時間がかかります。回線によっては 30 分以上です。

シリアルポートが複数あるときは、`--upload-port COM6` のように本体のポートを指定します。

書き込むと、すぐに顔が表示されます。

### 2. Module LLM に重ねる

電源を切ってから、本体の下に Module LLM を重ねます。

### 3. アシスタントで有効にする

端末の `config.local.json` に足して、サービスを再起動します。

```json
{
  "face": { "enabled": true }
}
```

```bash
systemctl restart assistant
```

ログに `顔の表示: 有効` と出れば、送信しています。

### 顔が変わらないとき

- 顔は出ているが変わらない: `config.local.json` の `face.enabled` と、ログの `顔の表示: 有効` を確認します。
- 端末から手で送って確かめる:

  ```bash
  python3 tools/face.py thinking
  python3 tools/face.py speaking happy
  python3 tools/face.py idle
  ```

- UART のピンは本体の種類で決め打ちしています(Basic: 受信 16 / 送信 17、Core2: 13 / 14、CoreS3: 18 / 17)。

### 注意

- UART への送信は、StackFlow の内部の仕組み(`ipc:///tmp/llm/5556.sock`)を使っています。ボタンの合図も、StackFlow が kws ユニット宛てに配るメッセージを横から読んでいます。どちらも公開 API ではないので、StackFlow の更新で変わる可能性があります。
- 顔の描画には [M5Stack-Avatar](https://github.com/stack-chan/m5stack-avatar)(MIT ライセンス)を使っています。
