# HealthOps

**Harvard AC215 course project**

HealthOps brings wearable readings from Apple Health and Google Health together with the workouts and meals you record. Ask about two devices that disagree, inspect the readings behind an answer, or use the body map to revisit a workout.

**[Open the live classroom demo](https://healthops-classroom-799925593771.us-central1.run.app)** · [Application design](docs/application-design.md) · [Testing guide](docs/testing.md)

<a href="https://healthops-classroom-799925593771.us-central1.run.app"><img src="docs/screenshots/web-demo/classroom-qr.png" width="128" height="128" alt="Scan to open the HealthOps classroom demo"></a>

The demo opens with synthetic wearable history. No sign-in or cloud credentials are required to visit. Workouts and meals you add are saved under your browser's visitor identity.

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

The outer LangGraph routes questions and executes the confirmed scope. Within that scope, summaries, coverage checks and ordinary comparisons use deterministic tools. Deep Agents handles conditional analyses, where the next step depends on an earlier result: it checks the trigger metric, then decides which follow-up associations to compute, only for sources that met the trigger. Its tools enforce that order and the confirmed scope, and a dedicated evaluation bank measures this path. Other scoped tasks, including device reconciliation, can enter the bounded LangGraph tool loop. The backend checks claims against tool evidence and checks any optional writer draft before display. Dedicated reference paths can add project or public sources.

External agents can use the same record tools through an MCP server at `/mcp`. Hosted agents such as ChatGPT connect with OAuth 2.1 (dynamic registration, a consent page, PKCE) to the synthetic demo account and a private journal per connection; header-based clients use a HealthOps token. `verify_claim` and `verify_trend` let the agent check a number or a change against the records before stating it, and two write tools log or delete reported workouts and meals. [MCP server](docs/mcp.md)

[Journal intake](src/api-service/healthops/assistant/journal_intake.py) · [Question routing](src/api-service/healthops/assistant/routed.py) · [Execution and verification](src/api-service/healthops/assistant/orchestrator.py) · [Conditional analysis](src/api-service/healthops/assistant/conditional.py)

## Tests and verification

On pushes and pull requests, CI builds the service images, runs lint checks, exercises FastAPI against PostgreSQL, and tests the web gateway and Chromium user journeys. The API and Python backend coverage gates are **70%**, above the course minimum of **50%**. Each run publishes test results and coverage artifacts. [Test commands and reports](docs/testing.md)

Live model evaluation runs separately from CI, and every release to the GKE showcase must pass it as a gate. The 133 synthetic live cases cover tool selection, compound journal questions, multilingual journal journeys, workout-date lookups and 10 conditional analyses on the Deep Agents path. The harness is model-agnostic: on December 6 the same cases ran on three models through the same pipeline.

| Model | Pass rate (Wilson 95%) | p50 | p95 | Cost per 1,000 requests |
|---|---:|---:|---:|---:|
| **Gemini 3.5 Flash-Lite (deployed)** | **128/133, 96.2%** (91.5–98.4%) | **2.17 s** | **4.58 s** | **$1.65** |
| Gemini 3.5 Flash, thinking minimal | 128/133, 96.2% (91.5–98.4%) | 2.87 s | 16.85 s | $7.91 |
| Gemini 3.5 Flash, default thinking | 115/133, 86.5% (79.6–91.3%) | 5.27 s | 28.33 s | over $7.83 |
| gpt-oss-120b (Vertex Model Garden) | 112/133, 84.2% (77.1–89.4%) | 2.31 s | 5.13 s | $0.56 |

Flash-Lite matches Flash on accuracy (paired McNemar p = 1.0) at a fifth of the cost and a much shorter latency tail; Flash with default thinking spent its output limit on reasoning, and gpt-oss-120b misread more requests. The pipeline was developed on Flash-Lite, so the table compares models on this pipeline rather than in general. Costs are list prices from the Cloud Billing Catalog. [Model comparison and failure analysis](docs/evidence/model-comparison-20261206.md) · [Evaluation method](docs/evaluation.md) · [Evaluation cases](src/api-service/eval)

## Deployment and scaling evidence

The classroom link uses a Cloud Run HTTPS entry point backed by the classroom VM. A public Assistant request confirmed the [v0.3 reconciliation model](docs/evidence/model-replacement-cloud-20261203.md#public-classroom-verification). A separate GKE deployment verified migrations, persistent PostgreSQL storage, Vertex access through Workload Identity and visitor isolation. During a two-minute readiness load test, the Horizontal Pod Autoscaler increased the API from **two to four ready Pods**. This exercise measured API CPU scaling; concurrent Gemini requests and database writes need separate load tests. [GKE run and observed scaling events](docs/evidence/gke-vertex-20261202.md)

Every merge to `main` deploys the GKE showcase through continuous delivery. After CI passes, the [delivery workflow](.github/workflows/cd.yml) runs the 133-case live evaluation as a release gate (a paired McNemar test against the committed baseline and a p95 latency limit) while it builds the images; the release then migrates the database, rolls out the new images, verifies a live answer and restores the previous images if verification fails. The first release from `main` ran on 2026-12-06. [First release and its checks](docs/evidence/cd-first-release-20261206.md) · [Release gate](docs/evaluation.md#release-gate)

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
