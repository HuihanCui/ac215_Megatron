#!/bin/bash
# gcloud wrapper for the context LLM: vLLM serving one Qwen3 4B model on one Cloud Run L4 GPU,
# used only while a synthetic data version is generated. Every command prints what it runs;
# billable actions (deploy, warm) refuse to run without --yes. Settings come from
# .local/cloud/context-llm.env (ignored by Git); template: context-llm.env.example.
#
# Verified against the Cloud Run documentation on 2026-11-28 (flags, L4 minimums 4 CPU / 16 GiB,
# first use of nvidia-l4 in a region is granted 3 GPUs with zonal redundancy off, startup probe
# window up to 1800 s for GPU services, public Docker Hub images allowed). Not yet run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
ENV_FILE="${CONTEXT_LLM_ENV_FILE:-$ROOT/.local/cloud/context-llm.env}"
[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE (template: $(dirname "$0")/context-llm.env.example)"; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
: "${PROJECT:?}" "${REGION:=us-central1}" "${SERVICE:=healthops-context-llm}"
: "${MODEL:=Qwen/Qwen3-4B-Instruct-2507}" "${IMAGE:=docker.io/vllm/vllm-openai:v0.11.0}"
: "${API_KEY:?set API_KEY (openssl rand -hex 24)}" "${HF_BUCKET:=}"
# The service runs as this account (created by `account`); never the project's default compute
# account, which may not exist (deleted in our project) and whose use needs actAs on it.
: "${SERVICE_ACCOUNT:=healthops-context-llm@${PROJECT}.iam.gserviceaccount.com}"
# GPU quota comes in two kinds; "without zonal redundancy" is cheaper but was not granted to
# our project on first use (2026-11-28). true tries the other quota (a few percent more per hour).
: "${GPU_ZONAL_REDUNDANCY:=false}"
if [ "$GPU_ZONAL_REDUNDANCY" = "true" ]; then redundancy_flag=--gpu-zonal-redundancy; else redundancy_flag=--no-gpu-zonal-redundancy; fi
G=(gcloud --project "$PROJECT")

run() { echo "+ $*"; "$@"; }
need_yes() { [ "${YES:-}" = "1" ] || { echo "billable: re-run with --yes"; exit 2; }; }

cmd="${1:-help}"; shift || true
for arg in "$@"; do [ "$arg" = "--yes" ] && YES=1; done

case "$cmd" in
  check)  # read-only: account, APIs, GPU quota in the region
    run "${G[@]}" config list
    run "${G[@]}" services list --enabled --filter='name:(run.googleapis.com OR artifactregistry.googleapis.com)' --format='value(name)'
    "${G[@]}" run regions list --format='value(name)' | grep -qx "$REGION" && echo "region $REGION: ok" || echo "region $REGION not listed for Cloud Run"
    run "${G[@]}" iam service-accounts describe "$SERVICE_ACCOUNT" --format='value(email)' || echo "service account missing: run $0 account"
    echo "GPU quota (0 before first use; the first deployment of nvidia-l4 in a region is granted 3 with zonal redundancy off):"
    run "${G[@]}" alpha services quota list --service=run.googleapis.com --consumer="projects/$PROJECT" --filter='metric:nvidia_l4' --format='table(metric,unit,consumerQuotaLimits.quotaBuckets.effectiveLimit)' || true
    ;;
  account)  # free: the service's own identity, with access to the bucket cache when HF_BUCKET is set
    "${G[@]}" iam service-accounts describe "$SERVICE_ACCOUNT" >/dev/null 2>&1 \
      || run "${G[@]}" iam service-accounts create "${SERVICE_ACCOUNT%%@*}" --display-name "HealthOps context LLM (vLLM on Cloud Run)"
    if [ -n "$HF_BUCKET" ]; then
      run gcloud storage buckets add-iam-policy-binding "gs://$HF_BUCKET" --project "$PROJECT" \
        --member "serviceAccount:$SERVICE_ACCOUNT" --role roles/storage.objectAdmin --condition=None >/dev/null
      echo "$SERVICE_ACCOUNT: objectAdmin on gs://$HF_BUCKET"
    fi
    ;;
  deploy) need_yes  # one L4 instance, kept warm (min 1) until `delete`
    "${G[@]}" iam service-accounts describe "$SERVICE_ACCOUNT" >/dev/null 2>&1 || { echo "missing $SERVICE_ACCOUNT: run $0 account first"; exit 1; }
    volume_args=()
    if [ -n "$HF_BUCKET" ]; then
      volume_args=(--add-volume "name=hf,type=cloud-storage,bucket=$HF_BUCKET"
                   --add-volume-mount "volume=hf,mount-path=/hf"
                   --set-env-vars "HF_HOME=/hf/hf-cache,VLLM_API_KEY=$API_KEY")
    else
      volume_args=(--set-env-vars "VLLM_API_KEY=$API_KEY")
    fi
    run "${G[@]}" run deploy "$SERVICE" --region "$REGION" --image "$IMAGE" \
      --execution-environment gen2 --allow-unauthenticated --ingress all --service-account "$SERVICE_ACCOUNT" \
      --gpu 1 --gpu-type nvidia-l4 "$redundancy_flag" --cpu 8 --memory 32Gi --no-cpu-throttling \
      --max-instances 1 --min-instances 1 --concurrency 64 --timeout 600 --port 8000 \
      --startup-probe "httpGet.path=/health,httpGet.port=8000,initialDelaySeconds=60,periodSeconds=15,timeoutSeconds=10,failureThreshold=100" \
      "${volume_args[@]}" \
      --args="--model,$MODEL,--dtype,bfloat16,--max-model-len,8192,--max-num-seqs,64,--gpu-memory-utilization,0.9,--host,0.0.0.0,--port,8000"
    "$0" url
    ;;
  url)
    run "${G[@]}" run services describe "$SERVICE" --region "$REGION" --format='value(status.url)'
    ;;
  probe)  # free: is the model served? (the same calls the synthesizer makes)
    url="$("${G[@]}" run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')"
    run curl -fsS --max-time 30 "$url/health" && echo " health ok"
    run curl -fsS --max-time 30 -H "Authorization: Bearer $API_KEY" "$url/v1/models"
    ;;
  status)
    run "${G[@]}" run services describe "$SERVICE" --region "$REGION" \
      --format='value(status.url,status.conditions[0].status,spec.template.spec.containers[0].resources.limits)'
    run "${G[@]}" run revisions list --service "$SERVICE" --region "$REGION" --format='table(name,active,status.conditions[0].status)'
    ;;
  logs)
    run "${G[@]}" run services logs read "$SERVICE" --region "$REGION" --limit 100
    ;;
  delete) need_yes  # stops all billing for this service
    run "${G[@]}" run services delete "$SERVICE" --region "$REGION" --quiet
    ;;
  *)
    echo "usage: $0 {check|account|deploy|url|probe|status|logs|delete} [--yes]"
    ;;
esac
