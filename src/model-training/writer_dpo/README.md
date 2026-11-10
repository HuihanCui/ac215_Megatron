# Qwen3-8B writer preference-training preparation

This component prepares a **final-writer-only DPO experiment** using NeMo RL with the
Megatron Core backend, BF16 frozen base weights and LoRA adapters. It is **not NF4 QLoRA**.
The application router, tool selection, SQL tools and evidence validation are unchanged.
The reconciliation models and `make train-vertex` remain separate workloads.

Status as of 2026-11-10: the pinned four-A100 runtime completed the three-step smoke,
passed the separate two-process checkpoint restore check (nine checks), and completed
60 formal optimizer steps on the approved 28/7 training/validation split. Final artifacts
were uploaded successfully. Validation preference accuracy is not generated-answer quality.
Adapter export and matched BF16 writer replay are the next acceptance gate; the phone API
continues to use its existing model until independent evaluation supports a deployment.

## Fixed experiment

The versioned [config.json](config.json) pins `Qwen/Qwen3-8B`, its HF revision, the NeMo RL
commit and hashes of the inspected upstream training/data interfaces. NeMo's own `uv.lock`
and Megatron Bridge submodule pin the GPU environment; do not install this into the CPU
reconciliation environment or mix arbitrary package versions.

| Setting | Value |
| --- | --- |
| Hardware | One node, four BF16-capable GPUs; planned A100 40 GB |
| Parallelism | TP=2, DP=2, PP=1, CP=1 |
| Adapter | LoRA rank 16, alpha 32, no dropout |
| Precision | BF16; no four-bit loading and no FP8 |
| Preference batch | 4 pairs globally, microbatch 1; each pair has two completions |
| Learning rate / DPO beta | 5e-6 / 0.1; pilot choices, not tuned results |
| Sequence bound | 8192 tokens; reject masked overlength examples |
| Smoke | At most 3 optimizer steps, same model/data/topology as training |
| Training | At most 10 epochs and 60 steps, whichever is reached first |
| Validation | All validation rows at start, each epoch and end |
| Checkpoints | Top two by validation loss; never select on the holdout |
| Execution bound | 7200 seconds for the training subprocess |

DP is derived by Megatron from world size / TP / PP / CP; it is not an invented NeMo
configuration field. The initial experiment does not compare topologies. A smoke run validates
execution and checkpoint creation, not answer quality or scaling performance. Check checkpoint
restore and export on the GPU before accepting the pilot. Ten epochs is a ceiling, not a target.

## Data approval and export

The final owner-approved pool contains 28 training and 7 validation pairs, with five additional
blocked cases excluded. On 2026-11-10 the owner confirmed the consolidated workbook, including
the latest three revised chosen completions. Historical pending decisions remain labeled as
superseded rather than being mistaken for the current approval. The bundle was re-exported
from that workbook with new pair approvals and a manifest bound to its SHA-256. The export
preserves the approved chosen wording and exact captured model inputs.
Previously reviewed development validation is not an independent benchmark.

`data.inspect` checks the exact captured messages and rejected model completion, synthetic
provenance, trace hashes, output shape and evidence references. It rejects changed writer
instructions, held-out traces, blocked candidates and train/validation group, prompt or evidence
overlap. It does not certify prose semantics: the reviewer must judge the chosen completion
against the actual evidence. Historical fixture replays remain labeled as reconstructions;
they are not relabeled as full-chain cohort runs.

Run from `src/model-training` with the service environment (or Python with PyYAML for preparation).
All paths below are examples of local artifact locations, not committed datasets:

```sh
python -m writer_dpo.data \
  --candidates ../../.local/outputs/writer-split-plan-20261108 \
  --system-prompt .local/writer-dpo-preparation-20261108/system-prompt.txt \
  --trace-root ../api-service/.local/eval/writer-multimetric-1108/full \
  --output .local/writer-review-next
```

The system prompt must be the unmodified `SYSTEM` from the application's
[narrative.py](../../api-service/healthops/assistant/narrative.py), not an Excel evidence summary.
The initial local preparation already saved that exact string. Audit output contains IDs,
hashes and a draft approval file. A reviewer approves the **specific prompt/chosen/rejected
hash and split**, identifies themselves and resolves any pending replacement. Do not approve
all rows automatically. Approval does not convert assistant-written prose into clinical truth.

To export after review, repeat the command with `--approvals <reviewed-file.json>` and a **new**
`--output .local/writer-bundle`. Export strips review commentary, spreadsheet summaries and
extra metadata. Only these three NeMo fields enter the loss:

- `prompt`: exact captured system/user message list, including the evidence packet;
- `chosen`: reviewed assistant JSON string (`answer` plus `evidence_ids`);
- `rejected`: exact observed assistant completion string.

The bundle manifest binds content hashes, split membership and approvals. Changing a completion
after review invalidates the approval; changing the export invalidates launch. Dataset contents
remain ignored and must be versioned privately with DVC before transfer; never commit them.

## GPU runtime preparation

1. Fetch the exact NeMo revision in `config.json`, initialize its submodules and retain its
   `uv.lock`. Use NVIDIA's [container build instructions](https://docs.nvidia.com/nemo/rl/nightly/docker.html)
   with that revision as `NRL_GIT_REF`, or use the matching `nemo_image` digest in config.json.
   The current source pin was reviewed against the previous development revision: the text DPO
   preference preprocessing is unchanged; unrelated rollout and checkpoint I/O changes do not
   alter this local-checkpoint experiment. Build/download before
   allocating GPUs. Inspect the pinned source's `docs/docker.md` if the documentation moves.
   The service's [Dockerfile.writer](../Dockerfile.writer) adds this launcher to that image:
   build it with `--build-arg NEMO_IMAGE=<registry/image>@sha256:<digest>` using
   `src/model-training` as build context. Its entry point runs `writer_dpo.launch`; pass the
   launch arguments below to the container. No datasets or model weights are copied into it.
2. In that environment, with this service on `PYTHONPATH`, run
   `python -m writer_dpo.snapshot --output <absolute-path>/.local/qwen3-8b`.
   This explicitly downloads the pinned HF **full weights**, not the Ollama GGUF. It records
   hashes for the model and tokenizer. This command downloads large files; it was not run as
   part of CPU preparation. Keep the snapshot and bundle mounted read-only during training.
3. Mount the checked NeMo checkout, service source and local artifacts at stable absolute paths
   inside a dedicated GPU container. The checkout must retain its Git revision metadata.
   Execute the following from NeMo's environment, with service source on `PYTHONPATH`:

```sh
python -m writer_dpo.launch \
  --bundle /workspace/.local/writer-bundle \
  --nemo-root /opt/nemo-rl \
  --snapshot /workspace/.local/qwen3-8b \
  --output /workspace/.local/writer-smoke-01 \
  --mode smoke --execute
```

Without `--execute`, the command verifies pins and artifacts and writes configuration only.
With it, the actual NeMo tokenizer/data processor runs first: any zero-weight overlength
example aborts rather than silently disappearing from training. The GPU count and BF16
capability are checked before the upstream trainer starts. NeMo manages its workers through
Ray; do not wrap this entry point in a second `torchrun` launcher.

`--mode train` starts a **fresh** run in a new output directory after a successful smoke run;
it does not silently resume from the smoke checkpoint. The upstream trainer supports resume,
and `--mode restore-check` now provides a separate two-process functional verification.
It saves after step one, restarts from that checkpoint, verifies the selected weights and
optimizer plus the restored step/sample cursor, then requires one more step and changed
weight files. Both phases retain the same scheduler horizon and dataset. CPU contract
tests exercise failures as well as success; the four-GPU restoration check passed on the pinned runtime on 2026-11-10. This does not claim bitwise equivalence.
No automated topology sweep,
automatic resource provisioning is performed by the launcher.

## Vertex execution and artifact transport

[cloudbuild-snapshot.yaml](cloudbuild-snapshot.yaml) downloads and hashes full weights on CPU.
Its exact-object SDK uploads work with an object-prefix IAM grant; `storage.objects.list` is
not required. Both CLI `rsync` and CLI `cp` attempted bucket listing in the observed builds,
so the preparation now uses the SDK directly and publishes its manifest last. [cloudbuild.yaml](cloudbuild.yaml) builds the training image from a minimal source
context. Neither build requires a GPU. The Dockerfile verifies NeMo's source revision and pinned
interface hashes. The GCS SDK lives in a separate, hash-locked I/O environment so it cannot
change NeMo's training dependencies. Its installation uses `uv --no-config` to exclude
upstream project dependency overrides. Supply `_RUNTIME_MIRROR` to the image build: the
pinned base is copied to Artifact Registry with checksum-verified `crane` v0.22.1 before
custom layers. The copy must retain the source digest. This avoids Docker unpack/recompression
during mirroring, which exceeded an hour in an observed build. The application build then
uses the immutable mirrored reference. The build has a one-hour timeout.

[vertex.py](vertex.py) writes a REST CustomJob specification: one `a2-highgpu-4g` worker with
four A100 40 GB GPUs, 500 GB boot disk, FLEX_START scheduling, a 30-minute queue limit and
a two-hour job limit. It does not submit the job. FLEX_START uses the preemptible quota bucket
but is not a Spot-preemptible job. Quota availability does not prove physical capacity.

[cloud.py](cloud.py) downloads only manifest-listed inputs, checks their SHA-256 values, runs
the existing launcher, and periodically uploads output changes. The final `receipt.json` is
uploaded last after a full output sync. Partial logs/checkpoints survive normal process failure
or termination when shutdown time permits; abrupt VM loss may retain only the last periodic copy.
A successful process without a checkpoint is not marked complete. Completion does not establish
checkpoint restore or model quality; those require separate verification before accepting training.
Inputs and outputs must use separate prefixes, and a generation-precondition claim prevents
two jobs from silently sharing an output directory. Use a new prefix for every attempt.

The preference bundle is tracked by an ignored private DVC repository and uploaded to GCS.
If local DVC lacks Application Default Credentials, the authenticated Google CLI can transport
that exact DVC cache and pointer; record this fallback rather than claiming `dvc push` succeeded.
Training receives only train/validation JSONL and its manifest, never the holdout or review sheets.

The 2026-11-10 local review export contains 28 training pairs and seven unchanged validation
pairs. Three development captures were added to the previous 25-pair export: explicit Chinese
sleep-duration units, a sparse Chinese sleep-week summary, and five-metric source attribution.
Their captured prompts, evidence and rejected outputs are unchanged; the final chosen
completions have the owner's explicit confirmation. They are not independent test cases.
The final training file differs from the earlier 28-pair package in exactly those three
chosen completions; the validation JSONL is byte-identical. The new immutable GCS bundle
prefix and manifest hash are passed explicitly to Vertex, preventing use of the older package.
At global batch size four, an epoch has
seven complete batches; this is a constraint of the pinned loader, not a general requirement
that every dataset size be divisible by its batch size. The five previously blocked pairs
remain excluded. The private review workbook retains historical decisions and the exact
current exported completions alongside the readable review rows.

The process timeout is not a billing cap and does not stop a VM. Run in a dedicated disposable
container and set an independent VM/Vertex job lifetime. Container teardown must stop Ray
workers, including after failure. Record image digest, CUDA/driver versions, GPU names, logs,
checkpoint hashes and actual wall time in the run evidence. TensorBoard/GPU metrics are enabled;
W&B records offline by default. Set `WANDB_MODE=online`, `WANDB_ENTITY`, `WANDB_PROJECT`
and inject `WANDB_API_KEY` at runtime to upload. Never put the key in a job specification.
The Vertex generator accepts `--wandb-mode online --wandb-entity YOUR_ENTITY
--wandb-project YOUR_PROJECT --wandb-secret-version projects/PROJECT/secrets/SECRET/versions/1`;
only that pinned resource name enters the specification. The worker identity needs access
to that specific secret. Keys are read into process memory, not run records.

[tracking.py](tracking.py) records the destination, run ID, dependency/runtime versions,
configuration, bundle/model hashes and source hashes. The pinned upstream logger records
training/validation loss, optimizer and timing/GPU metrics; [nemo_entry.py](nemo_entry.py)
adds the HealthOps provenance record. [restore.py](restore.py) writes individual restore
checks; [cloud.py](cloud.py) sets `restore_verified` in the receipt only after a successful
restore check. A W&B connection-only preflight is not a training run or a restore test.
For cloud jobs, the unique GCS output URI supplies the W&B run identity. Separate jobs must
not merge into one run just because every container uses the same local output directory.
Restarting a job with the same output identity retains its W&B identity; local runs default
to their resolved output path. The cloud output-prefix claim still prevents concurrent reuse.

## Evaluation before and after training

The [20 frozen scenarios](../../api-service/eval/writer-holdout-v1/README.md) already exist in
code, with a manifest hash and conditional rubrics. Do not regenerate or tune on them. The
historical baseline reached valid writer inputs for 11 scenarios; nine were blocked upstream.
They must not acquire invented evidence just to increase the writer denominator.

Use two separate measurements:

1. **Writer replay:** identical 11 captured prompts, base versus adapted writer. Run the base
   again using the same serving stack, tokenizer and precision as the adapter. Historical
   Ollama Q4 results remain contextual, not a controlled BF16 fine-tuning comparison.
2. **Full-chain regression:** unchanged 20 scenarios / 22 turns, with the original router and
   tool model. The evaluation-only dispatch adapter replaces exactly the writer call.

From `src/api-service`, after an authorized OpenAI-compatible serving endpoint exists:

```sh
uv run python -m scripts.eval_writer_checkpoint \
  --model-url "$WRITER_URL" --model "$WRITER_NAME" \
  --checkpoint-identity "$CHECKPOINT_HASH" --serving-precision bfloat16 \
  --output .local/eval/writer-checkpoint-base
```

Repeat for the selected adapter, using a different output directory. The endpoint must honor
`chat_template_kwargs.enable_thinking=false`. This is a vLLM-style interface contract, not a
verified deployment. Export Megatron adapters using the pinned upstream conversion tool and
verify loading before serving; this preparation does not claim that conversion has run.

Each replay writes raw outputs, mechanical checks and **pending** semantic review labels.
Fill `semantic_verdict` (`pass`, `partial`, `fail`) and `review_reason` against the frozen rubric,
preferably blind to model identity. A JSON/checker pass is not answer-quality success.

```sh
uv run python -m scripts.compare_writer_checkpoints \
  .local/eval/writer-checkpoint-base .local/eval/writer-checkpoint-adapter
```

The comparison requires all 11 inputs, matching serving settings and complete reviews. Report
pass counts and case-level regressions; this tiny test does not establish broad generalization.

For the separate full-chain run, use the existing isolated synthetic `healthops_test` database
and importer described in the holdout README:

```sh
uv run python -m scripts.eval_writer_chain --holdout \
  --database-url "$HEALTHOPS_TEST_DATABASE_URL" \
  --import-dir .local/eval/writer-holdout-v1/import \
  --model-url "$BASE_OLLAMA_URL" --model-dir .local/reconcile/w14 \
  --writer-url "$WRITER_URL" --writer-model "$WRITER_NAME" \
  --writer-identity "$CHECKPOINT_HASH" \
  --output .local/eval/writer-holdout-v1/after-dpo
```

This changes the evaluation harness only, not the live API's model routing. Keep the serving
precision/runtime identical for paired full-chain comparisons too. Do not deploy a candidate
based only on validation loss or reuse these test failures as training data.

## Local verification

```sh
# In src/model-training:
uv run pytest -q tests/test_writer_dpo.py
# In src/api-service:
uv run pytest -q tests/test_writer_checkpoint.py tests/test_writer_holdout.py \
  tests/test_writer_chain.py tests/test_chain_preferences.py
```

Tests cover approval binding, trace identity, leakage, tampering, batch loss, configuration
limits, timeout behavior and writer-only dispatch. They use tiny synthetic fixtures and fake
models; no real health data, inference endpoint or paid GPU is contacted.

### Artifact synchronization failures

The cloud wrapper skips file and directory symlinks without following their targets.
Canonical files remain publishable; aliases are not checkpoint evidence. Provisional
sync failures are logged and retried on the next cycle without terminating training.
After the subprocess exits, all artifacts are refreshed with up to three attempts.
The final receipt is uploaded separately and last; `artifacts_synced=false` forces
`completed=false` and `restore_verified=false`. A fully unavailable storage service
can still prevent receipt publication, which makes the cloud job fail explicitly.

Fused linear log-probabilities require `overlap_param_gather=false` in Megatron's
`distributed_data_parallel_config`. All three execution modes set it explicitly;
the launcher checks it again after NeMo merges inherited defaults, before dataset
preflight or worker initialization. A duplicate output claim exits without overwriting
prior artifacts and reports the existing receipt status plus the original training-log
location. Missing or unreadable receipts do not authorize reuse of an output prefix.

### Post-training export and paired replay

[posttrain.py](posttrain.py) verifies the completed training receipt and selected checkpoint
file hashes, reconstructs the pinned base Megatron checkpoint, and calls the hash-pinned
upstream LoRA-to-Hugging-Face converter. It exports a PEFT adapter and checks that its tensors
are finite and include learned, nonzero LoRA B weights. These checks are not a numerical
round-trip equivalence proof.

The subsequent base/adapted replay uses the same Transformers SDPA stack, BF16 precision,
tokenizer, greedy generation, 800-token output limit and thinking-disabled chat template.
The 11 original captured test inputs and two frozen duration inputs are hash-checked;
inputs are never truncated. This is a separate controlled comparison from historical Ollama
Q4 results. Raw outputs retain pending semantic labels, and no test data enters training.
The worker uploads stage logs and a final receipt, with a 90-minute subprocess bound;
the submitted Vertex job must also have a resource lifetime limit. No endpoint is exposed
and this runner does not alter production routing or provision resources itself.
