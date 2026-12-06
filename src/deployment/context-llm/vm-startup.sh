#!/bin/bash
# Compute Engine startup script of the context LLM VM (runs as root on every boot). Installs
# Docker Engine on the Deep Learning VM image (which ships the NVIDIA driver and container
# toolkit but not Docker), then runs the same vLLM container as the Cloud Run service, reading
# image, model and API key from the instance metadata set by vm.sh. Log: /var/log/context-llm.log
set -euo pipefail
exec > >(tee -a /var/log/context-llm.log) 2>&1
meta() { curl -sf -H 'Metadata-Flavor: Google' "http://metadata.google.internal/computeMetadata/v1/instance/attributes/$1"; }
echo "$(date -u +%FT%TZ) startup: begin"
if ! command -v docker >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq ca-certificates curl gnupg >/dev/null
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
  apt-get update -qq
  apt-get install -y -qq docker-ce docker-ce-cli containerd.io >/dev/null
  nvidia-ctk runtime configure --runtime=docker >/dev/null
  systemctl restart docker
  echo "$(date -u +%FT%TZ) startup: docker installed ($(docker --version))"
fi
nvidia-smi --query-gpu=name,driver_version --format=csv,noheader
mkdir -p /srv/hf
docker rm -f context-llm >/dev/null 2>&1 || true
docker run -d --name context-llm --restart unless-stopped --gpus all -p 8000:8000 --shm-size 4g \
  -v /srv/hf:/root/.cache/huggingface \
  -e VLLM_API_KEY="$(meta api-key)" -e VLLM_NO_USAGE_STATS=1 -e HF_HUB_DISABLE_TELEMETRY=1 \
  "$(meta image)" --model "$(meta model)" --dtype bfloat16 --max-model-len 8192 --max-num-seqs 64 \
  --gpu-memory-utilization 0.9 --host 0.0.0.0 --port 8000
echo "$(date -u +%FT%TZ) startup: vLLM container started; weights download on first boot (about 8 GB)"
