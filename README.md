# HealthOps

**Harvard AC215 course project**

HealthOps brings wearable readings from Apple Health and Google Health together with the workouts and meals you record. Ask about two devices that disagree, inspect the readings behind an answer, or use the body map to revisit a workout.

**[Open the live demo](https://8-232-168-238.sslip.io)** · **[Watch the video walkthrough](https://drive.google.com/file/d/1lvL4tVNYstzsY74v0zY8PC1pWatL5XzX/view?usp=sharing)** · **[Read the blog post](https://medium.com/@zackwuzack/healthops-2137e68a559c)**

[Application design](docs/application-design.md) · [Testing guide](docs/testing.md) · [Assistant reliability](#assistant-reliability-over-five-runs)

<a href="https://8-232-168-238.sslip.io"><img src="docs/screenshots/web-demo/showcase-qr.png" width="128" height="128" alt="Scan to open the HealthOps live demo"></a>

The demo runs on Google Kubernetes Engine and opens with synthetic wearable history. No sign-in or cloud credentials are required to visit. Workouts and meals you add are saved under your browser's visitor identity.

## Try HealthOps in two minutes

1. **Compare two devices.** Open **Ask your assistant** and choose “For my step counts yesterday, which device should I trust?” Expand the evidence card to see each source's step count and the reconciliation model's estimate. Closeness to that estimate describes agreement with the model; device accuracy would require an independent measurement.
2. **Record a workout and a meal.** Enter “Yesterday I did bench presses and had chicken salad for lunch.” Open **Workouts & meals**, select yesterday, and hover over the highlighted chest region to see the workout. The entries for that date also include the meal.

![A device reconciliation answer in the browser with the readings and model estimate](docs/screenshots/web-demo/vertex-reconciliation.png)

## Run locally

Install Docker with Compose v2. Configure Google Application Default Credentials (ADC) for an identity with Vertex AI access to your project. For a developer using the Google Cloud CLI, run `gcloud auth application-default login` once. From the repository root, substitute your project ID and run:

```sh
HEALTHOPS_VERTEX_PROJECT=your-project-id make web-demo
```

Compose starts PostgreSQL, runs migrations, initializes the synthetic demo history and starts the API and web gateway. Open the [web app](http://localhost:3000) or the [interactive API docs](http://localhost:8001/docs). Local Assistant requests use the configured project's Vertex AI quota and billing. [Compose configuration](compose.web-demo-vertex.yml)

## How the assistant works

[![HealthOps assistant workflow showing the Gemini intent router branching to journal operations or question scope, followed by execution and evidence checks](docs/diagrams/assistant-workflow.svg)](docs/diagrams/assistant-workflow.svg)

After input checks, Gemini selects a function. Journal operations can save, read or correct entries, undo a save, or use logged workout dates to look up wearable measurements. For a general question, Gemini selects `classify_journal_turn` with intent `other`. If no supported journal command matches, Python passes the question to Question Scope. A request can also combine a journal lookup with a follow-up question. The backend keeps the journal result and scopes the remaining question.

The outer LangGraph routes questions and executes the confirmed scope. Within that scope, summaries, coverage checks and ordinary comparisons use deterministic tools. Deep Agents handles conditional analyses, where the next step depends on an earlier result: it checks the trigger metric, then decides which follow-up associations to compute, only for sources that met the trigger. Its tools enforce that order and the confirmed scope, and a dedicated evaluation bank measures this path. For an explicit single-day, single-metric device comparison across all sources, the synthetic Gemini workflow runs a fixed tool plan through the same scope checks and verifier. Other scoped tasks can enter the bounded LangGraph tool loop. The backend checks claims against tool evidence and checks any optional writer draft before display. Dedicated reference paths can add project or public sources.

External agents can use the same record tools through an MCP server at `/mcp`. Hosted agents such as ChatGPT connect with OAuth 2.1 (dynamic registration, a consent page, PKCE) to the synthetic demo account and a private journal per connection; header-based clients use a HealthOps token. `verify_claim` and `verify_trend` let the agent check a number or a change against the records before stating it, and two write tools log or delete reported workouts and meals. [MCP server](docs/mcp.md)

[Journal intake](src/api-service/healthops/assistant/journal_intake.py) · [Question routing](src/api-service/healthops/assistant/routed.py) · [Execution and verification](src/api-service/healthops/assistant/orchestrator.py) · [Conditional analysis](src/api-service/healthops/assistant/conditional.py)

## Tests and verification

On pushes and pull requests, CI builds the service images, runs lint checks, exercises FastAPI against PostgreSQL, and tests the web gateway and Chromium user journeys. Every service enforces a **70%** line-coverage gate; on the latest inventory each service is between **80% and 99.6%**. Each run publishes test results and coverage artifacts. [Test commands and reports](docs/testing.md) · [Coverage inventory and untested functions](docs/evidence/ms5-coverage-20261210.md)

Live model evaluation runs separately from CI. Each release to the GKE showcase must pass a [single-run evaluation gate](docs/evaluation.md#release-gate). The 133 synthetic cases cover tool selection, compound journal questions, multilingual journal journeys, workout-date lookups and 10 conditional analyses on the Deep Agents path.

### Release latency

The [December 17 release check](https://github.com/HuihanCui/ac215_Megatron/actions/runs/49996963454) for [`260d2b0`](https://github.com/HuihanCui/ac215_Megatron/commit/260d2b036e2557c02fb381125ef07b65687bbd80) passed **126/133 tasks**. Across 150 in-process API requests to the synthetic application with real Vertex AI calls and the optional writer off, **p50 was 1.90 s** and **p95 was 5.56 s**. All ten conditional analyses finished within the agent deadline. Nine met every task requirement.

With the writer on, three requests through the deployed gateway for the step-count question above took 3.03 s, 9.74 s and 2.69 s. All three returned complete answers with evidence. These spot checks include network time and illustrate the variation a visitor can experience.

### Assistant reliability over five runs

On December 17, 2026, we evaluated [`e72bf04`](https://github.com/HuihanCui/ac215_Megatron/commit/e72bf04b2f550ec5c0e62f20b710149c241b6fa6) with Gemini 3.5 Flash-Lite on Vertex AI and the optional answer writer enabled. Five staggered runs used separate synthetic databases. Each task received one verdict per run, including tasks with multiple turns.

| Measure | What counted as a pass | Result |
|---|---|---:|
| **pass@5** | The task succeeded at least once in five runs | **128/133 (96.24%)** |
| **pass^5** | The task succeeded in all five runs | **118/133 (88.72%)** |
| Mean pass rate | Successful trials across all tasks and runs | **623/665 (93.68%)** |

Ten tasks had mixed outcomes and five failed every time. The graders measure task completion. For example, all 50 device comparisons passed, including one where the writer fell back to a verified summary. [Repeated trial method](docs/evaluation.md#repeated-trials) · [Scoring code](src/api-service/scripts/pass_at_k.py)

### Single-run model comparison

On December 6, 2026, we ran the same 133 cases once per model configuration through the same pipeline.

| Model | Pass rate (Wilson 95%) | p50 | p95 | Cost per 1,000 requests |
|---|---:|---:|---:|---:|
| **Gemini 3.5 Flash-Lite (deployed)** | **128/133, 96.2%** (91.5–98.4%) | **2.17 s** | **4.58 s** | **$1.65** |
| Gemini 3.5 Flash, thinking minimal | 128/133, 96.2% (91.5–98.4%) | 2.87 s | 16.85 s | $7.91 |
| Gemini 3.5 Flash, default thinking | 115/133, 86.5% (79.6–91.3%) | 5.27 s | 28.33 s | over $7.83 |
| gpt-oss-120b (Vertex Model Garden) | 112/133, 84.2% (77.1–89.4%) | 2.31 s | 5.13 s | $0.56 |

Flash-Lite matches Flash on accuracy (paired McNemar p = 1.0) at a fifth of the cost and a much shorter latency tail; Flash with default thinking spent its output limit on reasoning, and gpt-oss-120b misread more requests. The pipeline was developed on Flash-Lite, so the table compares models on this pipeline rather than in general. Costs are list prices from the Cloud Billing Catalog. [Model comparison and failure analysis](docs/evidence/model-comparison-20261206.md) · [Evaluation method](docs/evaluation.md) · [Evaluation cases](src/api-service/eval)

## Deploy

Three ways to run the application on Kubernetes, from least to most manual. Full command
sequences and the reasons behind each flag are in the [Vertex GKE runbook](src/deployment/kubernetes/VERTEX.md)
and the [Kubernetes tooling README](src/deployment/kubernetes/README.md).

**Continuous delivery (how the showcase is updated).** Merge to `main`. When CI passes, the
[delivery workflow](.github/workflows/cd.yml) builds the API and web images, runs the live
evaluation as a release gate, then calls `src/deployment/kubernetes/release.py` against the GKE
cluster: migrate the database, roll out the new image digests, verify a live answer, and restore
the previous images if verification fails. No operator step is needed.

**First deployment to GKE (one-time bootstrap).** Prerequisites: a Google Cloud project with
billing, Vertex AI and Kubernetes Engine enabled, an Artifact Registry repository, a node service
account, and locally Docker Buildx, `gcloud`, the GKE auth plugin, `kubectl`, Python 3.12 and `uv`.
From the repository root, with the variables set as in the runbook:

```sh
docker buildx build --platform linux/amd64 --push -t "$REG/api:$TAG" src/api-service
docker buildx build --platform linux/amd64 --push -t "$REG/web:$TAG" src/web-frontend
# create the network, the GKE Standard cluster with Workload Identity, and a global address (runbook)
python3 src/deployment/kubernetes/deploy_cloud.py --context "$(kubectl config current-context)" \
  --expected-cluster-uid "$(kubectl get ns kube-system -o jsonpath='{.metadata.uid}')" \
  --api-image "$(digest api)" --web-image "$(digest web)" --public-origin "$ORIGIN" \
  --kubeconfig "$KUBECONFIG" --output "$PWD/.local/$NAME/demo-state"
python3 src/deployment/kubernetes/public_ingress.py --origin "$ORIGIN" --address-name "$NAME" | kubectl apply -f -
kubectl -n healthops-demo get deploy,sts,pvc,hpa,ingress,managedcertificate
```

The renderer emits native Kubernetes JSON in phases (storage, migration, API, frontend) so the
database is migrated before the API rolls out. Cloud images are referenced by digest; secrets are
references and never appear in rendered configuration.

**Local cluster (kind).** Prerequisites: Docker, kind, kubectl, uv. Build the two images, load them
into the cluster, run `src/deployment/kubernetes/deploy_local.py`, then port-forward the
`web-frontend` service to open the app on `localhost:3001`. Exact commands are in the tooling README.

**Scaling.** The API runs under a Horizontal Pod Autoscaler (two to four Pods at 65 % CPU). To
scale by hand, remove the HPA temporarily and run
`kubectl -n healthops-demo scale deployment/demo-api --replicas=3`, wait for `rollout status`,
then repeat with one replica. Rerunning the bootstrap restores the configured minimum and the HPA.

## Deployment and scaling evidence

The live demo runs on GKE at a reserved static address with a Google-managed certificate: two API and two web Pods on one e2-standard-2 node, PostgreSQL on a persistent volume, and Vertex AI access through Workload Identity with no key file. The API image bundles the same checksum-pinned [v0.3 reconciliation model](docs/evidence/model-replacement-cloud-20261203.md) that the release gate evaluates. An earlier GKE run verified migrations, persistent storage and visitor isolation. During a two-minute readiness load test, the Horizontal Pod Autoscaler increased the API from **two to four ready Pods**. This exercise measured API CPU scaling; concurrent Gemini requests and database writes need separate load tests. [GKE run and observed scaling events](docs/evidence/gke-vertex-20261202.md)

After CI passes on `main`, the [delivery workflow](.github/workflows/cd.yml) builds the images and runs the 133-case live evaluation in parallel. If the evaluation gate blocks a release, the previous version stays live. If it passes, the workflow migrates the database, rolls out the new images, verifies a live answer and restores the previous images if verification fails. The first release from `main` ran on 2026-12-06. [First release and its checks](docs/evidence/cd-first-release-20261206.md) · [Release gate](docs/evaluation.md#release-gate)

## Model retraining

Retraining the reconciliation model is started by hand and recorded per run. The procedure is in [docs/model-replacement.md](docs/model-replacement.md):

1. Run the Vertex AI pipeline (prepare, train, compare, gate) on a registered `synthetic-v*` version.
2. Let the gate score the candidate and the re-scored champion on the same validation users against the versioned [promotion policy](src/model-training/training/promotion-policy-v1.json).
3. Write one evidence file per retraining.

The one completed retraining trained on synthetic-v0.3 ([run of record](docs/evidence/retrain-synthetic-v0.3-20261129.md)), passed the gate and replaced the champion ([replacement record](docs/evidence/model-replacement-cloud-20261203.md)). The accepted weights are published as the GitHub release `reconciliation-v0.3-models-v1`, and the GKE API image includes it.

An automated path exists but is switched off. There are two ways to trigger the workflow [retrain.yml](.github/workflows/retrain.yml):

1. From "Run workflow" on `main`
2. After a successful CI run on `main` that changed the reconciliation code or registered a new dataset.

It then trains, gates, builds the candidate API image and rolls it out with the same guarded release script as continuous delivery, rolling back if the champion changes or the candidate fails a serving check. It runs only when the repository variable `MS5_ML_ENABLED` is `true`, and that variable is not set, so every run so far was skipped at the first job.

We keep it off for three reasons. Our training data changes only when we publish a new synthetic version, which is a deliberate act, not a side effect of a commit. There is no stream of real user data that would make the model drift on its own. Each run costs about an hour of GPU on Vertex AI under a training identity and budget that are approved separately from the application's. A retraining that passes the gate replaces the model the showcase serves. Turning the automated path on is a configuration change, not a code change: set `MS5_ML_ENABLED` and the `MS5_ML_*` variables, then start a run from the Actions page.

## Known issues and limitations

**Data and models**

- Everything is trained, evaluated and demonstrated on synthetic data. The reconciliation model is calibrated against published daily statistics, not real users wearing both devices. Every estimate carries the `synthetic_model` warning and makes no clinical claim. No public dataset records the same person on two devices against a reference, and collecting one would need an IRB-approved study. We can only use synthetic data with known truth to measure error and attribution.
- All-day heart rate is not modelled: the calibration source publishes daily values only, and the Google Health connector does not sync continuous samples. A synthesizer cannot calibrate intra-day heart rates without real data. Moreover, continuous samples would exceed the tools' per-query record budget. Therefore, we choose to model average resting heart rate.

**Assistant**

- Guardrails are deterministic rules with regression tests against a scripted model. No adversarial testing against the live model has been done. Red-teaming the live model is separate work that needs a model budget per run and was not in scope.
- `explanation_status=model_generated` means the prose passed structural and sensitive-content checks, not that every number was re-verified after editing. The numbers users act on are in the verified evidence cards, which are computed by Python and shown next to the prose. A full re-verification after the editor pass would cost a third model call per answer, and we kept the two-call budget for latency.
- Four of the 133 live cases still fail on the deployed model because a source lookup finds nothing to cite: two over the project documentation and two over public reference passages. The assistant then replies that no supporting source was found instead of answering from memory; improving retrieval is open work. [Failure analysis](docs/evidence/model-comparison-20261206.md#what-the-failures-were)
- Prompts, router rules and tool schemas were developed on Gemini 3.5 Flash-Lite, and no prompt was tuned per model, so the three-model comparison ranks models on this pipeline, not in general. Each configuration ran once; the paired McNemar test separates model differences from run-to-run variation only in aggregate.
- External agents reach the synthetic demo account only. OAuth over MCP gives each connection (for example, one ChatGPT user) a private journal, but no one can sign in to their own health records on the public demo, because hosted models may only receive synthetic data.

**Deployment and tests**

- The scaling exercise measured API CPU only (two to four Pods). Concurrent Gemini requests were not load-tested because they are bounded by Vertex rate limits rather than by our Pods. Also, database writes are small per-visitor rows, and bulk data only comes from the synthetic initialiser, so no scale is needed. A class-size load test would spend model quota without changing what we deploy.
- The LLM is scripted in every automated test, so tests prove the wiring, not answer quality. Quality is measured by the 133 cases of live evaluation that gates each release. Calling a model inside CI would make every push cost money and make tests non-deterministic. Therefore, we kept the live evaluation as a release gate, with a paired statistical test against the committed baseline.
- One nondeterministic case can block a release. The multilingual group allows no regression. Between December 6 and 11 the Spanish heart-rate journey failed in three of seven gate runs on unchanged API code. The router sometimes added a metric that the question never named, most often resting heart rate, so the server asked which metrics were meant. Now, when a stray metric is the only problem, the router asks the model once more. In 36 live samples of that question, the first proposal added a stray metric 11 times, and one question still needed clarification after the second call. The gate does not yet retest a regressed case before blocking; the planned rule is to block only when at least two of three attempts fail.
- The showcase has no high availability: one zonal cluster, one node and one PostgreSQL primary, so a node or zone failure takes it offline until GKE replaces the node. Releases change only the image digests; configuration such as the model name or the MCP public URL is changed by an operator in the API's ConfigMap.
- Latency figures come from one laptop (model comparison) or one GitHub runner (release gate) calling Vertex AI. A visitor's latency also depends on their network and on Vertex load. The gate's p95 limit covers end-to-end time including Vertex AI: on December 10 it blocked four runs while Vertex responded slowly, although every call succeeded and the API code was unchanged since the December 6 release.

## Earlier milestones and technical reports

Milestone 3 used **Qwen3-8B** for the self-hosted assistant. The router established the question's scope, tools computed evidence, and an optional writer turned verified findings into a readable answer. We used **Direct Preference Optimization (DPO)** to tune the writer using preferred and rejected responses. The tuned writer was compared on serving speed and accepted outputs ([serving comparison](docs/evidence/serving-l4-comparison-20261126.md)); the showcase then moved to Gemini through Vertex AI, so the self-hosted writer is not deployed. [Writer training code](src/model-training/writer_dpo) · [Preference data preparation](docs/evidence/writer-dpo-preparation-20261108.md)

<details>
<summary>Milestone 3 agent workflow · Qwen3-8B</summary>

[![Milestone 3 assistant pipeline from input screening to evidence and final checks](docs/diagrams/healthops-assistant-pipeline-simple.svg)](docs/diagrams/healthops-assistant-pipeline-simple.svg)

</details>

For cross-device reconciliation, **synthetic-v0.2** contained **5,000 simulated users**. The user-level split assigned **3,494 to training, 750 to validation and 756 to testing**. We compared LightGBM, a Transformer and conditional diffusion on sleep duration, steps and resting heart rate. [Training results and held-out comparisons](docs/evidence/model-training-results.md)

### Milestone 4 deliverables

| Course deliverable | What to inspect |
| --- | --- |
| Application design | [Design document](docs/application-design.md) with the [early wireframe and screenshots](docs/app-mockup/README.md), user flows, architecture, data flow, sequence diagrams and API contract |
| APIs and frontend | [FastAPI service](src/api-service/README.md), [browser frontend](src/web-frontend/README.md) and [iOS Apple Health companion](src/frontend-app/README.md) |
| Continuous integration | [GitHub Actions workflow](.github/workflows/ci.yml) and [runs on the milestone4 branch](https://github.com/HuihanCui/ac215_Megatron/actions/workflows/ci.yml?query=branch%3Amilestone4) |
| Automated tests and coverage | [API tests](src/api-service/tests), [browser journeys](src/web-frontend/tests/test_browser.py), and per-service coverage reports attached to CI runs |
| Test documentation | [Testing guide](docs/testing.md) with the tools, fixtures, local commands and scope of each suite |
