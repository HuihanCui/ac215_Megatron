# Gemini demo on GKE, December 2, 2026

The application release at `b068686` ran on a fresh zonal GKE Standard cluster with
Dataplane V2 and one e2-standard-2 node. The migration Job completed. PostgreSQL
bound a 10 GiB RWO volume. Two API Pods and two web Pods became ready. The release
used immutable API and web image digests. The cluster used the API Pod's Google
workload identity for Vertex. No Google credential file was mounted on GKE.

## Observed requests

- An ordinary resting-heart-rate question completed with two evidence cards. The API
  timing report recorded successful Gemini intake and routing calls. The final HTTPS
  release check took 2.159 s for its one question. This is a single observation.
- Two independent Chromium browser contexts visited the same managed HTTPS origin.
  One logged bench presses and one logged spinach ravioli in the Assistant. Each
  opened Workouts & meals, refreshed the page, saw its own entry, and did not see
  the other context's entry.
- An isolated local Compose project also started via the Vertex demo target, with
  alternate host ports to avoid disturbing an existing installation. A real question
  returned two cards in 1.995 s.

## Scaling evidence

Six concurrent connections from the frontend Pod sent 24,724 successful API readiness
requests over 120 seconds. The API started at two replicas. HPA recorded the following
event and the Deployment reported all four replicas ready.

```text
SuccessfulRescale    New size: 4; reason: cpu resource utilization (percentage of request) above target
demo-api             cpu: 323%/65%    MINPODS 2    MAXPODS 4    REPLICAS 4
deployment/demo-api  READY 4/4
```

With the HPA temporarily removed, the following manual scale operations completed.
The HPA was reapplied before the final release.

```bash
for replicas in 3 1 2; do
  kubectl -n healthops-demo scale deployment/demo-api --replicas="$replicas"
  kubectl -n healthops-demo rollout status deployment/demo-api
  kubectl -n healthops-demo get deployment/demo-api
done
```

```text
NAME       READY   UP-TO-DATE   AVAILABLE
demo-api   3/3     3            3
demo-api   1/1     1            1
demo-api   2/2     2            2
```

Readiness traffic exercised API CPU scaling. It did not issue concurrent paid Gemini
requests or simulate 100 classroom journal submissions. Vertex capacity, per-Pod
assistant concurrency, shared rate limits and SQL write throughput have separate
limits. The SQL primary and node pool remained at one instance each.

## Release and CI

The release script ran the migration, rolled out both replacements and verified an
answer through the public gateway with its HTTPS visitor cookie. The release was
invoked by the operator. Automatic GitHub deployment on a successful main merge and
automatic model retraining/promotion remain distinct final acceptance items.

- [Deployment commands and cleanup](../../src/deployment/kubernetes/VERTEX.md)
- [Milestone 4 application CI](https://github.com/HuihanCui/ac215_Megatron/actions/runs/46847275699)
- [Agent workflow CI](https://github.com/HuihanCui/ac215_Megatron/actions/runs/46842644316)
