#!/usr/bin/env bash
# 端末(Module LLM / AX630C)側のセットアップ。端末の root シェルで実行する。
#   bash /opt/voice-assistant/deploy/install.sh
# 前提: 端末がインターネットに繋がっていて、時計が合っていること(docs/device-setup.md 参照)。
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
export DEBIAN_FRONTEND=noninteractive

# --- StackFlow の apt ソース ---
mkdir -p /etc/apt/keyrings
wget -qO /etc/apt/keyrings/StackFlow.gpg https://repo.llm.m5stack.com/m5stack-apt-repo/key/StackFlow.gpg
echo 'deb [arch=arm64 signed-by=/etc/apt/keyrings/StackFlow.gpg] https://repo.llm.m5stack.com/m5stack-apt-repo jammy ax630c' \
  > /etc/apt/sources.list.d/StackFlow.list
apt-get update

# --- StackFlow 本体と各ユニット(出荷時の 1.3 から更新される) ---
apt-get install -y -o Dpkg::Options::=--force-confold \
  lib-llm llm-sys llm-audio llm-kws llm-vad llm-whisper llm-llm llm-melotts llm-asr llm-tts

# --- 日本語用モデル(起動語と LLM のモデルは出荷時から入っている) ---
apt-get install -y llm-model-whisper-tiny llm-model-silero-vad llm-model-melotts-ja-jp

# --- PC から受け取った音声を再生するのに使う ---
apt-get install -y python3-zmq

# --- 起動語の感度(既定値では反応しにくい) ---
python3 "$APP_DIR/tools/kws_sensitivity.py" 0.1 2.0

# --- 自動起動 ---
sed "s#/opt/voice-assistant#$APP_DIR#g" "$APP_DIR/deploy/assistant.service" \
  > /etc/systemd/system/assistant.service
systemctl daemon-reload
systemctl enable assistant
systemctl restart assistant

echo "完了。ログ: journalctl -u assistant -f"
