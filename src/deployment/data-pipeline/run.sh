#!/bin/bash
# Run the data pipeline (synthea -> collect -> process -> synthesize) as Vertex AI custom jobs
# on the team bucket, one job per stage, with the service images built by Cloud Build. Every
# command prints what it runs; billable actions (build, submit, all) refuse to run without --yes.
# Settings: .local/cloud/data-pipeline.env (ignored by Git; template: data-pipeline.env.example).
#
# Written from the Vertex AI and Cloud Build documentation and the existing training job
# (src/model-training/vertex/submit.sh) on 2026-11-28. Not yet run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
HERE="$ROOT/src/deployment/data-pipeline"
ENV_FILE="${DATA_PIPELINE_ENV_FILE:-$ROOT/.local/cloud/data-pipeline.env}"
LLM_ENV_FILE="${CONTEXT_LLM_ENV_FILE:-$ROOT/.local/cloud/context-llm.env}"
[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE (template: $HERE/data-pipeline.env.example)"; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
: "${PROJECT:?}" "${REGION:=us-east4}" "${BUCKET:?}" "${REPOSITORY:=healthops}" "${SERVICE_ACCOUNT:?}"
: "${BUILD_SERVICE_ACCOUNT:=}" "${RAW_DATA_VERSION:?}" "${CANONICAL_DATA_VERSION:?}" "${SYNTHETIC_DATA_VERSION:?}"
GIT_COMMIT="$(git -C "$ROOT" describe --always --dirty 2>/dev/null || echo unknown)"
REGISTRY="${REGION}-docker.pkg.dev/${PROJECT}/${REPOSITORY}"
G=(gcloud --project "$PROJECT")
STAGES=(synthea collect process synthesize)
export PROJECT REGION BUCKET SERVICE_ACCOUNT GIT_COMMIT
export RAW_DATA_VERSION CANONICAL_DATA_VERSION SYNTHETIC_DATA_VERSION BIDSLEEP_INCLUDE_MOTION
export CONTEXT_LLM_BASE_URL CONTEXT_LLM_API_KEY CONTEXT_LLM_CONCURRENCY

run() { echo "+ $*"; "$@"; }
need_yes() { [ "${YES:-}" = "1" ] || { echo "billable: re-run with --yes"; exit 2; }; }
service_of() {
  case "$1" in
    synthea) echo synthea-generator ;; collect) echo data-collector ;;
    process) echo data-processor ;; synthesize) echo data-synthesizer ;;
    *) echo "unknown stage $1 (one of: ${STAGES[*]})" >&2; return 1 ;;
  esac
}
image_of() { echo "$REGISTRY/$(service_of "$1"):$GIT_COMMIT"; }
version_of() {
  case "$1" in
    synthea|collect) echo "$RAW_DATA_VERSION" ;; process) echo "$CANONICAL_DATA_VERSION" ;;
    synthesize) echo "$SYNTHETIC_DATA_VERSION" ;;
  esac
}
# The synthesize stage talks to the context LLM service: URL from deploy.sh, key from its env file.
llm_endpoint() {
  if [ -z "${CONTEXT_LLM_BASE_URL:-}" ] && [ -f "$LLM_ENV_FILE" ]; then
    # Cloud Run service first, else the VM (vm.sh); both print the URL as their last line.
    # Either may not exist: a failing lookup must not abort the script (set -e, pipefail).
    CONTEXT_LLM_BASE_URL="$("$ROOT/src/deployment/context-llm/deploy.sh" url 2>/dev/null | tail -n 1 || true)"
    case "$CONTEXT_LLM_BASE_URL" in
      https://*) ;;
      *) CONTEXT_LLM_BASE_URL="$("$ROOT/src/deployment/context-llm/vm.sh" url 2>/dev/null | tail -n 1 || true)" ;;
    esac
    case "$CONTEXT_LLM_BASE_URL" in http://*|https://*) ;; *) CONTEXT_LLM_BASE_URL="" ;; esac
  fi
  if [ -z "${CONTEXT_LLM_API_KEY:-}" ] && [ -f "$LLM_ENV_FILE" ]; then
    CONTEXT_LLM_API_KEY="$(sed -n 's/^API_KEY=//p' "$LLM_ENV_FILE" | tr -d '"' | tail -n 1 || true)"
  fi
  export CONTEXT_LLM_BASE_URL CONTEXT_LLM_API_KEY
}
job_id() {  # resource name of the newest job with this display name
  "${G[@]}" ai custom-jobs list --region "$REGION" --filter="displayName=$1" \
    --sort-by=~createTime --limit=1 --format='value(name)'
}
wait_for() {  # poll one job (resource name) until it ends; non-zero unless it succeeded
  local job="$1" state
  while true; do
    state="$("${G[@]}" ai custom-jobs describe "$job" --region "$REGION" --format='value(state)')"
    echo "$(date -u +%H:%M:%S) $job: $state"
    case "$state" in
      JOB_STATE_SUCCEEDED) return 0 ;;
      JOB_STATE_FAILED|JOB_STATE_CANCELLED|JOB_STATE_EXPIRED) return 1 ;;
    esac
    sleep "${POLL_SECONDS:-120}"
  done
}

cmd="${1:-help}"; shift || true
args=()
for arg in "$@"; do [ "$arg" = "--yes" ] && YES=1 || args+=("$arg"); done
set -- "${args[@]+"${args[@]}"}"

case "$cmd" in
  check)  # read-only: account, APIs, bucket, registry, versions already in the bucket
    run "${G[@]}" config list
    run "${G[@]}" services list --enabled \
      --filter='name:(aiplatform.googleapis.com OR artifactregistry.googleapis.com OR cloudbuild.googleapis.com)' \
      --format='value(name)'
    run gsutil ls "gs://$BUCKET/data/manifests/" || echo "no manifests in gs://$BUCKET/data/manifests/ yet"
    run "${G[@]}" artifacts repositories describe "$REPOSITORY" --location "$REGION" --format='value(name)'
    for stage in "${STAGES[@]}"; do
      if "${G[@]}" artifacts docker images describe "$(image_of "$stage")" >/dev/null 2>&1; then
        echo "image $(image_of "$stage"): present"
      else
        echo "image $(image_of "$stage"): to build"
      fi
    done
    llm_endpoint
    echo "context LLM: ${CONTEXT_LLM_BASE_URL:-<unset>} key=$([ -n "${CONTEXT_LLM_API_KEY:-}" ] && echo set || echo unset)"
    ;;
  configs)  # free: the configs/ folder the jobs read, under the commit they were taken from
    [[ "$GIT_COMMIT" == *-dirty ]] && echo "note: uncommitted changes; manifests will say $GIT_COMMIT"
    run gsutil -m rsync -r -d "$ROOT/configs" "gs://$BUCKET/configs/$GIT_COMMIT"
    ;;
  build) need_yes  # cents: one Cloud Build per stage image, skipped when the tag exists
    for stage in "${@:-${STAGES[@]}}"; do
      image="$(image_of "$stage")"
      if "${G[@]}" artifacts docker images describe "$image" >/dev/null 2>&1; then
        echo "$image exists, skipping build"; continue
      fi
      build_args=(--config "$HERE/cloudbuild.yaml" --substitutions "_IMAGE=$image" --quiet)
      [ -n "$BUILD_SERVICE_ACCOUNT" ] && build_args+=(--service-account "projects/$PROJECT/serviceAccounts/$BUILD_SERVICE_ACCOUNT")
      run "${G[@]}" builds submit "$ROOT/src/$(service_of "$stage")" "${build_args[@]}"
    done
    ;;
  render)  # free: print the job spec of a stage
    stage="${1:?stage}"; [ "$stage" = synthesize ] && llm_endpoint
    IMAGE="$(image_of "$stage")" python3 "$HERE/render_job.py" "$stage"
    ;;
  submit) need_yes  # billable: one Vertex AI custom job for the stage
    stage="${1:?stage}"; [ "$stage" = synthesize ] && llm_endpoint
    image="$(image_of "$stage")"
    "${G[@]}" artifacts docker images describe "$image" >/dev/null 2>&1 || { echo "$image missing: run build first"; exit 1; }
    gsutil -q stat "gs://$BUCKET/configs/$GIT_COMMIT/baseline.yaml" || { echo "configs missing in the bucket: run configs first"; exit 1; }
    name="healthops-data-$stage-$(version_of "$stage")-$(date -u +%Y%m%dT%H%M%SZ)"
    spec="$(mktemp)"
    IMAGE="$image" python3 "$HERE/render_job.py" "$stage" > "$spec"
    run "${G[@]}" ai custom-jobs create --region "$REGION" --display-name "$name" --config "$spec"
    rm -f "$spec"
    job="$(job_id "$name")"
    echo "$(date -u +%FT%TZ) $stage $name $job" >> "$ROOT/.local/cloud/data-pipeline.jobs"
    echo "submitted $name"
    echo "  logs:   $0 logs $name"
    echo "  wait:   $0 wait $name"
    ;;
  wait)  # free: block until the job (display name) ends
    wait_for "$(job_id "${1:?display name}")"
    ;;
  all) need_yes  # the four stages in order, each after the previous one succeeded
    "$0" configs
    "$0" build --yes
    for stage in "${STAGES[@]}"; do
      "$0" submit "$stage" --yes
      name="$(tail -n 1 "$ROOT/.local/cloud/data-pipeline.jobs" | awk '{print $3}')"
      wait_for "$(job_id "$name")" || { echo "$stage failed; see: $0 logs $name"; exit 1; }
    done
    echo "all stages finished; next: $0 fetch, then make dvc-track"
    ;;
  status)
    run "${G[@]}" ai custom-jobs list --region "$REGION" --filter='displayName:healthops-data-' \
      --sort-by=~createTime --limit 12 --format='table(displayName,state,createTime,endTime)'
    ;;
  logs)
    run "${G[@]}" ai custom-jobs stream-logs "$(job_id "${1:?display name}")" --region "$REGION"
    ;;
  fetch)  # free (egress): copy the finished versions and manifests into data/ for make dvc-track
    for version in "$RAW_DATA_VERSION" "$CANONICAL_DATA_VERSION" "$SYNTHETIC_DATA_VERSION"; do
      case "$version" in
        raw-*) dir="data/raw/$version" ;; canonical-*) dir="data/processed/canonical/$version" ;;
        synthetic-*) dir="data/synthetic/$version" ;;
      esac
      if ! gsutil -q stat "gs://$BUCKET/data/manifests/$version.yaml"; then
        echo "$version has no manifest in the bucket; skipped"; continue
      fi
      mkdir -p "$ROOT/$dir" "$ROOT/data/manifests"
      run gsutil -m rsync -r "gs://$BUCKET/data/$dir" "$ROOT/$dir"
      run gsutil cp "gs://$BUCKET/data/manifests/$version.yaml" "$ROOT/data/manifests/"
    done
    echo "next: make dvc-track, then commit data/manifests/*.yaml and the new .dvc files"
    ;;
  report)  # free: the version checks on the fetched synthetic version
    out="${1:-$ROOT/docs/evidence/$SYNTHETIC_DATA_VERSION-checks.md}"
    run uv run --directory "$ROOT/src/data-synthesizer" synthetic-report \
      --version "$SYNTHETIC_DATA_VERSION" --data-root "$ROOT/data" \
      --baseline "$ROOT/data/manifests/synthetic-v0.2.yaml" --out "$out"
    ;;
  *)
    echo "usage: $0 {check|configs|build|render <stage>|submit <stage>|wait <job>|all|status|logs <job>|fetch|report [file]} [--yes]"
    echo "stages, in order: ${STAGES[*]}"
    ;;
esac
