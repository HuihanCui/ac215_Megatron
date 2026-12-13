# HealthOps

## Problem

With wearables from Apple Watch and Fitbit to Oura and WHOOP, tracking your health has never been easier. But what happens when they disagree?

![One simulated person, one week, two step counts that never match](images/problem-step-chart.png)

HealthOps is a trust layer for your wearable data. It brings your wearable records together, gives one estimate with a prediction interval when they disagree, and lets you inspect the measurements behind every answer.

## Data

### Real data

Two public datasets ground the project:

- [NetHealth](https://zenodo.org/records/21904040) (623 Fitbit users)
- [BIDSleep](https://physionet.org/content/bidsleep-dataset/1.0.1/) (253 Apple Watch nights).

Neither records the same person on both devices next to a reference measurement, so there is no ground truth, so we built one.

### Synthetic data

We simulated 50,000 people, 20,000 wearing Apple watch, 20,000 wearing FitBit, and 10,000 wearing both devices. Individuals have both hidden true measurements and device readings with bias and random noise. True measurements are calibrated on the two real datasets. Device bias is obtained through priors from published validation studies report ([sources](https://github.com/HuihanCui/ac215_Megatron/blob/main/docs/device-bias.md)).

![The simulation keeps the true value, so every estimate can be scored](images/data-simulation.png)

## Approach

### The reconciliation model

A Transformer reads the last 14 days from whichever devices you wear and returns an estimate of the true value with a 90% prediction interval.

### The AI assistant

Google's Gemini receives the user’s question and does the following:

1. Analyze the problem
2. Select the appropriate tools to use
3. Write reply and provide evidence cards

### Deterministic tools

Language models are prone to making up numbers, so ours never does the math. Every figure is calculated by deterministic code from your stored records. That code builds the evidence card shown under each reply, and the assistant's claims are checked against it.

### Deployment

Everything runs in containers on Google Kubernetes Engine. Each release is scored on a set of test questions and blocked if it does worse than a recorded baseline or runs too slow.

## System architecture

The diagram below has four blocks.

- **Users and devices.** The iOS app uploads Apple Health records, a connector pulls Fitbit records from the Google Health API. After the record upload, both the app and the browser can be used to view the overview, ask questions, and log workouts and meals.
- **The cluster.** On Google Kubernetes Engine, a web gateway serves the page and forwards requests to one FastAPI service. That service holds the canonical schema, the deterministic tools, the reconciliation model and the assistant, which calls Gemini on Vertex AI. Records, journal entries and reference texts live in PostgreSQL with pgvector. An autoscaler grows the API from two to four pods under load.
- **GitHub Actions.** Every push is linted, built and tested. A merge to main is released only after the live evaluation passes.
- **Offline data and model.** In our data pipeline, the simulated people come from Synthea, an open-source patient generator. Our synthesizer adds their daily values and device readings, and DVC versions the result. A Vertex AI pipeline trains the 14-day Transformer on a GPU, a promotion gate compares each candidate with the current model on the same users, and the accepted model is used in the API image.

![HealthOps technical architecture: users and devices, the cluster on Google Kubernetes Engine, GitHub Actions, and the offline data and model pipeline](images/system-architecture.png)

## Results

Evaluated on the held-out test set, the mean errors of our model estimates are smaller, and the prediction intervals of our model are very close to the target range.

| Measurement | Averaging both devices | HealthOps model | 90% Prediction Interval |
|---|---|---|---|
| Sleep | 18.6 min | 12.2 min | 0.917 |
| Steps | 1,209 | 998 | 0.900 |
| Resting heart rate | 1.69 bpm | 1.17 bpm | 0.906 |

## Demo

The [live demo](https://8-232-168-238.sslip.io) opens a simulated account with no sign-in.

**1. See the gap.** The Overview tab draws each source as its own line.

![The Overview tab of the HealthOps web app, with one line per source in the Steps card](images/demo-1-overview.png)

**2. Ask about it.** Ask which device to trust, and the reply shows both readings, the estimate and its evidence.

![The Ask your assistant tab of the HealthOps web app, with an answer and its evidence card open](images/demo-2-ask.png)

## Why it matters

With two devices, you no longer have to pick a favorite or average them in your head.

- **One number to plan around.** A single estimate for your sleep, steps or resting heart rate, with a prediction interval that says how sure it is.
- **Answers, not charts.** Ask how you slept this week in plain words, or log a workout or a meal in one sentence.
- **No blind faith.** Every answer opens to the readings and calculations behind it.

Even with a single device, HealthOps is still useful: every answer comes with the measurements and calculations behind it, so you can check the evidence instead of taking a number on faith.

Without an answer key you cannot tell a good model from a confident one. Simulated data with known truth gave us one.

With HealthOps, you are not just tracking your health. You are understanding your data, and knowing how far you can trust it. Disclaimer: HealthOps does not give medical advice. Please consult a doctor for professional questions.
