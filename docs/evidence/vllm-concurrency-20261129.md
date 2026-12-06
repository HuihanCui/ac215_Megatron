# Shared vLLM synthetic concurrency validation: 2026-11-29

## Observed result

The updated router/tool-model and Step 32 Writer path passed one real browser-gateway
smoke and 21/21 measured API requests across concurrency one, two and four. Four additional
per-user warmups passed. The gateway smoke returned two evidence cards, a generated
narrative, and complete status in 25.368 seconds of API time; its reconciliation preflight
also verified the pinned accepted checkpoint. This is bounded functional and capacity
validation, not a broad semantic-quality score or a production load certification.

## Environment and authorization

- Source: milestone4 revision `0706776`, plus the new bounded concurrency harness.
- Owner authorization: $3 budget, synthetic data only, two-hour automatic STOP, cleanup
  of newly created resources. Existing teammate and personal-data deployments excluded.
- Initial global GPU quota was limit 1, usage 0; us-central1 L4 was also 1/0. The previously
  denied request for a limit of 2 was not resubmitted because quota was already available.
- us-central1-a and us-central1-b returned stockout; us-central1-c allocated the isolated
  g2-standard-4 VM with one L4, 4 vCPU, 16 GiB host RAM and a 100 GB balanced disk.
- vLLM 0.32.0 image digest:
  `sha256:befccf0e7e4089aa23926bb6f887a85c0d46c2a99e6de5c5ffdf5cb7957c5b34`.
- Qwen3-8B BF16 base, snapshot `b968826d9c46dd6066d109eabc6255188de91218`, and
  rank-16 Step 32 LoRA. The independent verifier checked 12 base files and 2 adapter files.
- Served names: `Qwen/Qwen3-8B` and `healthops-writer-focused16-step32-bf16`.
- Model context limit 8,192; max sequences 4; GPU utilization setting 0.90; prefix caching
  enabled. API admission limit 4 and rate limit 60/minute were test-only overrides.
- API, browser gateway and synthetic database ran locally in Docker. Only inference ran
  on the L4, through a loopback SSH/IAP tunnel. No public inference endpoint was exposed.

The VM service identity could not read the artifact objects. No IAM policy was changed;
artifact retrieval used a short-lived authenticated session passed through SSH stdin,
without writing the token to a file. Artifacts, credentials and raw reports remain local
or on the temporary test VM, outside Git.

## Measurement

The harness checked `/v1/me` for four distinct synthetic identities before inference.
Each identity had synthetic demo history. A thread barrier released each batch together;
three batches were measured at each concurrency after four serial warmups. All used the
same explicit-date steps question. The acceptance contract requires exact model identities,
answered/complete status, generated narrative and at least one evidence card.

| Concurrent clients | Accepted requests | Median client seconds | Maximum client seconds | Accepted answers/second |
| --- | --- | --- | --- | --- |
| 1 | 3/3 | 17.01 | 17.09 | 0.0588 |
| 2 | 6/6 | 18.07 | 18.54 | 0.1097 |
| 4 | 12/12 | 18.83 | 18.98 | 0.2116 |

The batch-based accepted throughput at concurrency four was 3.60 times the serial
baseline for this repeated, warm workload. This does not compare vLLM against Ollama.
All 84 measured model-call spans retained non-null inference-server generation metrics,
alongside API monotonic-clock spans. TTFT is not a pure prefill-only duration.

One-second Prometheus sampling observed peak running requests of 1, 2 and 4 respectively.
No waiting requests were observed in the samples; the cumulative preemption counter stayed
at zero. Peak sampled KV cache use was approximately 21.6%, 21.8% and 22.2%. Sampling may
miss sub-second queues. The engine reported 22,320 KV-cache tokens, equivalent to 2.72
full-length 8,192-token sequences, so this does not prove four maximum-length requests
can remain resident together.

## Cold startup and limits

The first VM setup downloaded weights and a large container image. Weight loading took
78.75 seconds; model loading reported 15.36 GiB of GPU memory. Engine initialization
(profile, KV cache and warmup) reported 101.38 seconds, including 70.53 seconds of
compilation. These setup costs are excluded from the warm request table.

Repeated identical prompts and similarly shaped synthetic histories benefit from prefix
caching. These 3/6/12 samples are too small for robust tail-latency claims. Distinct account
authentication is verified, but this load test alone does not establish cross-user data
isolation or correctness for every question. Mixed workloads, long contexts, sustained
load, cancellation and larger concurrency remain separate experiments.

## Code and local verification

- [Concurrency harness](../../scripts/benchmark_model_concurrency.py): synthetic identity
  checks, synchronized requests, accepted-response checks and timing summaries.
- [Harness tests](../../scripts/tests/test_model_concurrency.py): a second barrier inside
  the mock server proves four requests actually overlap; other cases reject non-synthetic
  or duplicate identities and preserve failures without exception text.
- [Serving instructions](../../src/deployment/vllm/README.md).

The concurrency and existing serving-benchmark unit suites passed 11 tests. Ruff checks,
format checks and public-content checks passed. Unit tests validate the harness; the
measurements above came from the real GPU, not those mocks.

## Handoff and resource status

The browser entry is `http://127.0.0.1:3000/#ask` on the owner's computer. It remains
available for the owner's requested manual router/Writer review. This is not a public
share link. Resources are still active for that review; cleanup is not yet complete.
The local watchdog is scheduled to begin cleanup at 20:03:03 UTC (15:03 New York) and
restore the existing CPU demo configuration. The VM also has a separate 7,200-second
maximum run duration with STOP. No new commits or pushes were made in this session.

## Manual-review incident: private tunnel disconnected

At 18:49 UTC the owner reported model-unavailable messages on two questions. The GPU
VM and vLLM container were still running, but no process listened on local port 8003
and the forwarding process had exited. The original connection reused an administrative
SSH control master configured with `ControlPersist=120`, unsuitable for an unattended
manual-review forwarding connection. Benchmark success did not establish tunnel longevity.

The session helper was changed to use a dedicated `ControlMaster=no`, `-S none` tunnel
with SSH keepalives. A local supervisor reconnects only until this session enters cleanup
or reaches its existing deadline. It cannot provision a VM. No model weights, API routing
policy, real-data environment or budget/deadline was changed.

After recovery, the two synthetic reproductions no longer returned model-unavailable:
the cold-advice question returned the configured medical-advice refusal; the device-trust
question selected reconciliation and asked for a single day. Additional longevity and
clarification-continuation results are recorded below when completed.

The date continuation (`yesterday`) also completed reconciliation with one evidence
card and a generated Step 32 Writer narrative. The response distinguished proximity
to a synthetic-trained estimate from device accuracy. Seven model-health probes across
150.6 seconds passed on the recovered main tunnel. A separate application-idle tunnel
check is recorded separately to avoid confusing periodic traffic with true idleness.

The independent dedicated connection remained open for 150.09 seconds without
application traffic and then returned HTTP 200. That temporary test connection was
closed afterward; the supervised owner-facing tunnel remains active. This verifies
survival beyond the former 120-second idle configuration, not indefinite network uptime.
