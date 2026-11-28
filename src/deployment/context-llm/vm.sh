#!/bin/bash
# Context LLM on a Compute Engine L4 VM instead of Cloud Run, for regions where Cloud Run has no
# GPUs (Toronto, northamerica-northeast2). Same vLLM image, model, API key, port and probes as
# deploy.sh, so the synthesizer and the data pipeline see no difference except the URL (plain
# http://<ip>:8000; the bearer key protects /v1). Every command prints what it runs; billable
# actions (create) refuse to run without --yes. Settings: .local/cloud/context-llm.env plus the
# VM_* values below (defaults in context-llm.env.example).
#
# Written on 2026-11-28 from the Compute Engine documentation and src/deployment/scripts/vm.sh
# (the same image family ran Docker + NVIDIA containers on 2026-10-18). Not yet run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
HERE="$ROOT/src/deployment/context-llm"
ENV_FILE="${CONTEXT_LLM_ENV_FILE:-$ROOT/.local/cloud/context-llm.env}"
[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE (template: $HERE/context-llm.env.example)"; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
: "${PROJECT:?}" "${MODEL:=Qwen/Qwen3-4B-Instruct-2507}" "${IMAGE:=docker.io/vllm/vllm-openai:v0.11.0}"
: "${API_KEY:?set API_KEY (openssl rand -hex 24)}"
: "${VM_ZONE:=northamerica-northeast2-a}" "${VM_NAME:=healthops-context-llm}" "${VM_MACHINE:=g2-standard-4}"
: "${VM_DISK_GB:=100}" "${VM_NETWORK:=default}" "${VM_IMAGE_FAMILY:=common-cu129-ubuntu-2204-nvidia-580}"
: "${VM_MAX_RUN:=12h}"
REGION="${VM_ZONE%-*}"
G=(gcloud --project "$PROJECT")
TAG=context-llm

run() { echo "+ $*"; "$@"; }
need_yes() { [ "${YES:-}" = "1" ] || { echo "billable: re-run with --yes"; exit 2; }; }
ip() { "${G[@]}" compute instances describe "$VM_NAME" --zone "$VM_ZONE" --format='value(networkInterfaces[0].accessConfigs[0].natIP)'; }

cmd="${1:-help}"; shift || true
for arg in "$@"; do [ "$arg" = "--yes" ] && YES=1; done

case "$cmd" in
  check)  # read-only: quotas in the region, image, machine type, network
    run "${G[@]}" compute project-info describe --format='value(quotas.filter(metric:GPUS_ALL_REGIONS))'
    run "${G[@]}" compute regions describe "$REGION" --format='value(quotas.filter(metric:NVIDIA_L4_GPUS))'
    run "${G[@]}" compute images describe-from-family "$VM_IMAGE_FAMILY" --project deeplearning-platform-release --format='value(name,creationTimestamp,status)'
    run "${G[@]}" compute machine-types describe "$VM_MACHINE" --zone "$VM_ZONE" --format='value(guestCpus,memoryMb,accelerators)'
    run "${G[@]}" compute networks describe "$VM_NETWORK" --format='value(name)'
    ;;
  firewall)  # free: port 8000 of tagged VMs reachable from anywhere (the API key protects /v1)
    "${G[@]}" compute firewall-rules describe "$VM_NETWORK-$TAG" >/dev/null 2>&1 && echo "firewall rule $VM_NETWORK-$TAG exists" || \
      run "${G[@]}" compute firewall-rules create "$VM_NETWORK-$TAG" --network "$VM_NETWORK" --allow tcp:8000 --target-tags "$TAG" --source-ranges 0.0.0.0/0
    ;;
  create) need_yes  # one L4 VM; the guest installs Docker and starts vLLM from vm-startup.sh
    "$0" firewall
    run "${G[@]}" compute instances create "$VM_NAME" --zone "$VM_ZONE" --machine-type "$VM_MACHINE" \
      --image-family "$VM_IMAGE_FAMILY" --image-project deeplearning-platform-release \
      --boot-disk-size "${VM_DISK_GB}GB" --boot-disk-type pd-balanced --maintenance-policy TERMINATE \
      --max-run-duration "$VM_MAX_RUN" --instance-termination-action STOP \
      --network "$VM_NETWORK" --tags "$TAG" --no-service-account --no-scopes \
      --metadata-from-file startup-script="$HERE/vm-startup.sh" \
      --metadata "image=$IMAGE,model=$MODEL,api-key=$API_KEY,install-nvidia-driver=False"
    echo "created; the guest installs Docker and downloads the weights (10-20 min). Watch: $0 logs; then $0 probe"
    "$0" url
    ;;
  url)
    echo "http://$(ip):8000"
    ;;
  probe)  # free: the same calls the synthesizer makes
    url="http://$(ip):8000"
    run curl -fsS --max-time 30 "$url/health" && echo " health ok"
    run curl -fsS --max-time 30 -H "Authorization: Bearer $API_KEY" "$url/v1/models"
    ;;
  status)
    run "${G[@]}" compute instances list --filter="name=$VM_NAME" --format='table(name,zone.basename(),status,machineType.basename(),networkInterfaces[0].accessConfigs[0].natIP,scheduling.maxRunDuration)'
    ;;
  logs)  # the startup script's output (Docker install, container start), no SSH needed
    run "${G[@]}" compute instances get-serial-port-output "$VM_NAME" --zone "$VM_ZONE" 2>/dev/null | grep -E "startup|context-llm|docker|nvidia|error|Error" | tail -n 40
    ;;
  delete) need_yes  # VM and its disk (weights cache included); the firewall rule is free and stays
    run "${G[@]}" compute instances delete "$VM_NAME" --zone "$VM_ZONE" --delete-disks all --quiet
    ;;
  *)
    echo "usage: $0 {check|firewall|create|url|probe|status|logs|delete} [--yes]"
    ;;
esac
