# Shared vLLM validation attempt: 2026-11-29

## Scope and outcome

The owner authorized a $3 isolated synthetic-data validation session with a two-hour
GPU automatic STOP: verify Qwen3-8B BF16 routing and the Step 32 LoRA Writer, then
measure concurrency two and four. No GKE or personal-data deployment was included.
The source revision was `0706776927778b80a552218409dd93265199575f`.

The session could not allocate a GPU. All three attempts in us-central1-a, us-central1-b
and us-central1-c returned `QUOTA_EXCEEDED`: project-wide `GPUS_ALL_REGIONS` was
limit 1, usage 1. An existing teammate L4 VM was running in another region. The earlier
regional quota check was insufficient; future preflight must check both project-wide
and regional quotas before creating session networking. This was a quota rejection,
not evidence of regional GPU stockout.

No GPU VM or boot disk was successfully created. No model server was started, no
synthetic question was submitted to a new server, and no concurrency result was measured.
The existing teammate VM was left running. Personal-data services were not changed.

## Preparation and cleanup evidence

- Read-only artifact checks found the pinned base manifest and Step 32 adapter objects.
  This established availability, not a new downloaded-weight checksum verification.
- The intended VM was g2-standard-4, one L4, 100 GB balanced disk, with automatic STOP
  after 7,200 seconds. A separate 105-minute cleanup watchdog was started.
- Session networking was restricted to IAP SSH. No public inference endpoint was created.
- Cleanup completed at 06:45:48 UTC on 2026-11-29. Compute API checks confirmed the
  session firewall, subnet and network absent, and no session VM or disk in any attempted
  zone. The cleanup watchdog subsequently exited.
- Existing stopped model VMs remained stopped; the teammate GPU VM remained running.
- No GPU runtime was consumed by this attempt. This is not a final billing statement.

Raw operation records, resource intent, cleanup results and synthetic-only configuration
remain local and are not committed. No credentials, model weights or health records are
included in this report.

## Remaining acceptance

The updated router/Writer end-to-end flow and concurrency one/two/four remain unverified
on a fresh GPU. Resume only when authorized quota is available. Waiting for the existing
GPU workload to finish or obtaining approval to increase the project-wide quota are
possible next steps; stopping another workload was not authorized. A new zone alone
cannot bypass a project-wide quota limit. Earlier benchmark measurements are historical
and are not results of this attempt.

## Global quota increase request

The owner subsequently authorized requesting a global GPU limit of 2 and continuing
the same $3 validation after approval. On 2026-11-29 at 07:02:11 UTC, Cloud Quotas
accepted an update to the existing `GPUS-ALL-REGIONS-per-project` preference.
The returned preferred value was 2, granted value 1, with `reconciling: true`.
Request trace ID: `e9b1e990-4058-47cc-9989-5adee00dcf51`. Submission is not approval.
At 07:02:17 UTC, the request transitioned to `Quota request denied`; granted value
remained 1 and reconciliation ended. No detailed denial reason was returned. A fresh
Compute Engine check confirmed global limit 1, usage 1, and us-central1 L4 limit 1,
usage 0. This request is denied, not pending. No duplicate request was submitted.

[Cloud Quotas is free of charge](https://docs.cloud.google.com/docs/quotas/billing-questions).
Increasing the limit does not start a VM or reserve GPU capacity. No payment or
capacity reservation was made. The existing teammate VM remains outside this scope.

The first REST attempt was rejected because the user credential's implicit quota
consumer was the shared CLI project. Explicitly attributing the request to this
project with `X-Goog-User-Project`, as documented for user-authenticated REST requests,
allowed submission. No other project's quota was changed.

Before resuming, check both the actual Compute Engine global limit/usage and the
us-central1 L4 limit/usage. Preserve the two-hour automatic STOP, separate cleanup
watchdog and synthetic-only data boundary; delete new test resources afterward.
