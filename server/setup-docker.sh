#!/usr/bin/env bash
# Docker Engine と NVIDIA Container Toolkit を Ubuntu に入れる(WSL2 でも通常の Ubuntu でも同じ)。
#   sudo bash server/setup-docker.sh
# 前提: ホスト側に NVIDIA ドライバーが入っていて、nvidia-smi が動くこと。
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "root で実行してください: sudo bash $0" >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
. /etc/os-release

apt-get update
apt-get install -y ca-certificates curl gnupg

# --- Docker Engine(公式リポジトリ) ---
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${UBUNTU_CODENAME:-$VERSION_CODENAME} stable" \
  > /etc/apt/sources.list.d/docker.list

# --- NVIDIA Container Toolkit(公式リポジトリ) ---
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | gpg --dearmor --yes -o /etc/apt/keyrings/nvidia-container-toolkit.gpg
curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/etc/apt/keyrings/nvidia-container-toolkit.gpg] https://#g' \
  > /etc/apt/sources.list.d/nvidia-container-toolkit.list

apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin nvidia-container-toolkit

nvidia-ctk runtime configure --runtime=docker
systemctl enable --now docker
systemctl restart docker

# sudo なしで docker を使えるようにする(再ログイン後に有効)
if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != root ]; then
  usermod -aG docker "$SUDO_USER"
fi

docker --version
docker compose version
echo "GPU がコンテナから見えるかの確認:"
docker run --rm --gpus all ubuntu:24.04 nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
