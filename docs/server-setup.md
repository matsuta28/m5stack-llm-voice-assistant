# PC 側サーバーのセットアップ

LLM(Ollama)と音声合成(VOICEVOX)を、Docker で PC に立てる手順です。
Windows(WSL2)と Linux のどちらでも、同じ `server/docker-compose.yml` を使います。

実機は Windows 11 + WSL2 Ubuntu 24.04、GPU は RTX 5060 Ti(16GB)です。

## 必要なもの

- NVIDIA の GPU とドライバー(`nvidia-smi` が動くこと)。VRAM は 12GB 以上が目安
- 空きディスク 30GB 程度(コンテナ 2 つで約 17GB、LLM のモデルで約 8GB)
- Windows の場合: WSL2 と Ubuntu

GPU が無い場合は、VOICEVOX の CPU 版と小さい LLM でも動きます(末尾の「GPU が無い場合」)。

## 1. Docker を入れる

Windows では、Linux 用のコンテナは WSL2 の上で動きます。Docker Desktop を入れても中身は WSL2 で、GPU をコンテナから使えるのも WSL2 経由だけです。ここでは WSL2 の Ubuntu に Docker Engine を直接入れます。

WSL2 の Ubuntu(または Linux の PC)で:

```bash
sudo bash server/setup-docker.sh
```

Docker Engine と NVIDIA Container Toolkit が入り、最後にコンテナから GPU が見えるかを確認します。GPU 名が表示されれば成功です。

## 2. サーバーを起動する

```bash
cd server
sudo docker compose up -d --build                      # 初回は約 20GB をダウンロード
sudo docker compose exec ollama ollama pull gemma3:12b # 約 8GB
```

確認:

```bash
curl -s localhost:50021/version       # VOICEVOX のバージョン
curl -s localhost:11434/api/version   # Ollama のバージョン
curl -s localhost:50022/health        # 音声認識。{"model": "large-v3-turbo", "device": "cuda"}
```

音声認識は、初回の起動時にモデル(約 1.6GB)を取得します。終わるまで `/health` は応答しません。進み具合は `sudo docker compose logs -f asr` で見られます。

どれも `restart: unless-stopped` なので、Docker が起動すれば自動で立ち上がります。

## 3. LAN からのアクセスを許可する

端末(Module LLM)から PC のポート 11434、50021、50022 に届くようにします。

### Windows(WSL2)の場合

WSL2 は既定では PC の内側の別ネットワークにいるため、LAN から直接は届きません。WSL2 を「ミラーモード」にして、PC と同じアドレスで待ち受けるようにします。

1. `%USERPROFILE%\.wslconfig` に次を書く。

   ```ini
   [wsl2]
   networkingMode=mirrored
   ```

2. WSL を再起動する(コンテナも一度止まります)。

   ```powershell
   wsl --shutdown
   ```

3. **管理者の PowerShell** で、端末の IP アドレスだけを許可する。

   ```powershell
   .\server\open-firewall.ps1 -DeviceIp 192.168.0.20
   ```

   規則を消すときは `.\server\open-firewall.ps1 -Remove`。

   「スクリプトの実行が無効になっている」と出て実行できない場合は、その 1 回だけ許可して実行します。

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\server\open-firewall.ps1 -DeviceIp 192.168.0.20
   ```

4. タスクトレイのアプリを入れる(管理者でなくてよい)。サーバーを動かし続ける役目と、オンオフの切り替えを受け持ちます。使い方は下の「サーバーを止める・再開する」。

   ```powershell
   .\server\install-tray.ps1
   ```

   WSL2 は、使っているプロセスが無くなると自動で停止し、コンテナも止まります。アプリは、サーバーを動かしている間だけ、何もしないプロセスを 1 つ動かし続けて、それを防ぎます。ディストリビューション名が `Ubuntu` でない場合は `-Distro 名前`、登録を消すときは `-Remove` を付けます。

   Windows の Python 3 が必要です。Python の部品 pystray と Pillow が入ります。

   PC を起動しただけでは始まりません。Windows に**ログオンした時点**で始まります。

### Linux の場合

ファイアウォール(ufw など)を使っているなら、端末の IP からの 3 ポートを許可します。

```bash
sudo ufw allow from 192.168.0.20 to any port 11434,50021,50022 proto tcp
```

### 共通の注意

- Ollama、VOICEVOX、音声認識サーバーには認証がありません。**許可する送信元は端末の IP だけにして、インターネットには公開しないでください。**
- PC と端末の IP アドレスが変わると繋がらなくなります。ルーターで DHCP の固定割り当てを設定しておくと安定します。

## 4. 端末に PC のアドレスを教える

端末の `/opt/voice-assistant/config.local.json` に書きます。

```json
{
  "remote": {
    "enabled": true,
    "llm_url": "http://192.168.0.10:11434",
    "tts_url": "http://192.168.0.10:50021",
    "asr_url": "http://192.168.0.10:50022"
  }
}
```

`asr_url` を書くと、起動語かボタンのあとに録音した 1 発話を PC に送って認識します。書かなければ、音声認識は端末内(whisper-tiny)のままで、音声は端末から出ません。

```bash
systemctl restart assistant
journalctl -u assistant -n 20     # 「PC サーバー: 繋がります」と出れば成功
```

## サーバーを止める・再開する(Windows)

サーバーは、動いている間 GPU メモリを 12〜13GB 使い続けます。ゲームなどで GPU を使いたいときは、タスクトレイ(画面右下)のさやの形のアイコンを右クリックして切り替えます。アイコンが見えないときは、トレイの「^」の中にあります。

| メニュー | 動き |
|---|---|
| 開始 | サーバーを始める。16 秒ほどで起動し、端末は 1 分ほどで PC の声に戻る |
| 停止(GPU を空ける) | コンテナを止める。GPU メモリが空く。WSL は動いたままなので、PC のメモリを 1〜2GB 使い続ける |
| 完全に停止(WSL も止める) | WSL(このディストリビューションだけ)も止める。PC のメモリも空く。同じ Ubuntu でしているほかの作業も止まる |
| 終了 | アプリを閉じるだけ。サーバーの状態は変わらない |

アイコンの色は、緑が動作中、灰が停止中、黄が切り替え中です。カーソルを乗せると、状態と GPU メモリの使用量が出ます。

- 止めている間、端末は端末内のモデルで答えます。再開すれば、端末が自分で気づいて PC に戻ります。端末側の操作は要りません。
- ログオンしたときは、**最後に選んだ状態のまま**です。止めて PC を落としたら、次も止まったまま始まります。
- ゲーム中に「開始」すると、GPU メモリが足りず、LLM が遅くなることがあります。

コマンドでも同じことができます。

```powershell
python server\control.py status
python server\control.py on
python server\control.py off          # コンテナだけ止める
python server\control.py off --full   # WSL ごと止める
```

## 声を変える

`remote.speaker` に VOICEVOX の話者 ID を指定します。一覧は次で取得できます。

```bash
curl -s localhost:50021/speakers | python3 -c "import json,sys; [print(st['id'], s['name'], st['name']) for s in json.load(sys.stdin) for st in s['styles']]"
```

VOICEVOX の音声は、キャラクターごとに利用規約があります。作ったものを公開する場合は「VOICEVOX:ずんだもん」のようなクレジット表記が必要です。各キャラクターの規約を確認してください。

## 音声認識を変える

PC の音声認識は [faster-whisper](https://github.com/SYSTRAN/faster-whisper) で、既定のモデルは `large-v3-turbo`(VRAM 約 2GB)です。`server/.env` に書いて変えられます。

```bash
ASR_MODEL=large-v3            # より正確だが重い(VRAM 約 4GB)
ASR_MODEL=small               # 軽い
ASR_PROMPT=ずんだもん、VOICEVOX   # よく使う固有名詞を書いておくと、聞き取られやすくなる
```

```bash
sudo docker compose up -d asr
```

聞き取りの切り出し方は、端末の `config.local.json` の `listen` で調整します。

| 項目 | 既定 | 意味 |
|---|---|---|
| `level` | 80 | これより大きい音を声とみなす。周りがうるさくて録音が終わらないときは上げる |
| `silence` | 0.9 | 話し終わりとみなす無音の長さ(秒)。途中で切られるなら長くする |
| `wait` | 6 | 話し始めを待つ長さ(秒) |
| `max` | 15 | 1 発話の上限(秒) |

## LLM を変える

`remote.llm_model` に Ollama のモデル名を指定し、PC で `ollama pull <モデル名>` を実行します。VRAM 16GB なら 12〜14B 級、8GB なら 4〜7B 級が目安です。

## GPU が無い場合

```bash
VOICEVOX_IMAGE=voicevox/voicevox_engine:cpu-latest sudo -E docker compose up -d
```

`docker-compose.yml` の `deploy:` ブロック(GPU の指定)を 2 か所とも削除し、LLM は `gemma3:4b` などの小さいモデルにします。
