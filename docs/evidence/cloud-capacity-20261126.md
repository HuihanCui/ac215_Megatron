# Follow-up cloud capacity validation, 2026-11-26

## Scope and result

Source baseline: main `6ea3f06fc0844e795e294c1b0e05ac3df60d7888`.
The owner approved another two-hour isolated validation with a $5 allowance, limited to
us-central1. One L4 had to be allocated before creating GKE, HTTPS or a temporary synthetic
bucket, configuring ML federation, or starting the CPU Vertex pipeline. Failure to obtain
L4 capacity required cleanup without starting those later stages or changing region.

The session started at 2026-11-27 00:06:48 UTC (November 26, 19:06:48 US Eastern).
Each requested VM was `g2-standard-4`, one NVIDIA L4, with a 100 GB boot disk and a
two-hour automatic STOP setting. Requests were sequential; no successful VM was allocated.

| Zone | Observed Compute operation result | Follow-up observation |
| --- | --- | --- |
| us-central1-a | `ZONE_RESOURCE_POOL_EXHAUSTED_WITH_DETAILS`, HTTP 503, L4 stockout | Named VM and disk absent |
| us-central1-b | `ZONE_RESOURCE_POOL_EXHAUSTED_WITH_DETAILS`, HTTP 503, L4 stockout | Named VM and disk absent |
| us-central1-c | `ZONE_RESOURCE_POOL_EXHAUSTED_WITH_DETAILS`, HTTP 503, L4 stockout | Named VM and disk absent |

This is an allocation failure, not a model, application, IAM or training test result.
No GKE cluster, HTTPS entry point, Vertex job, synthetic bucket or new ML identity was
created. No GitHub cloud enable variables were set. The previous three GPU VMs were read
only for status and remained TERMINATED; the personal data environment was not changed.

## Cleanup evidence

The temporary IAP firewall, subnet and VPC were deleted. Cleanup waited for each delete
operation to finish and then checked that the resource was absent. It also checked for the
named VM and boot disk in all three attempted zones. Cleanup completed at
2026-11-27 00:11:13 UTC (November 26, 19:11:13 US Eastern), well before the scheduled
105-minute cleanup deadline. The local deadline watcher exited after confirmed cleanup.

The operation ledger and cleanup response are archived privately. They contain cloud account
metadata and are not committed. This summary records the observed outcomes without exposing
credentials or copying private operation responses. No training or GPU compute session ran;
this is not a statement of a finalized cloud bill. Previously retained course registry storage
and identity configuration are unchanged.

## Acceptance impact

[Main CI 45908174517](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45908174517)
passed for the baseline revision. Cloud CD and ML activation remain disabled. This session
adds no successful cloud Writer, GitHub federation, automatic image release, Vertex training
or remote model-promotion evidence. Those items remain unchecked in [PLAN.md](../../PLAN.md).

Previous [GKE platform checks](kubernetes-gcp-20261126.md),
[local real-model release checks](reconciliation-local-20261126.md) and
[L4 serving measurements](serving-l4-comparison-20261126.md) remain valid within their own
stated environments. They do not substitute for the missing end-to-end cloud run.

Another cloud attempt needs a new bounded operating window or an approved change to the
GPU-first prerequisite; this unsuccessful session does not authorize unattended later retries.
Event hosting, final publication links and owner-completed course forms remain separate gates.
