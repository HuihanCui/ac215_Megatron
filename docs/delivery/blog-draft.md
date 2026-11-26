# Building a health-history assistant that can show its work

Draft for the final course blog. Not published. The article below distinguishes local and temporary cloud
observations available on November 26, 2026.

---

A wearable can collect thousands of measurements without making a simple question easy to answer. “How did my resting heart rate change this week?” sounds straightforward, but answering it requires choosing a time range, identifying the right metric, handling missing days, and explaining which records support the conclusion. When two devices disagree, a fluent sentence alone is not enough.

HealthOps is our attempt to make that process inspectable. The browser demonstration uses a synthetic account with activity, sleep, and heart-rate history. A separate iOS adapter supports the owner's application development workflow. Keeping those entry points separate lets us demonstrate the system without turning personal health records into classroom examples, evaluation fixtures, or screenshots.

The interface begins with the records. Visitors can inspect available dates, view daily measurements, and ask a question. Missing data and an observed zero remain different states. The assistant can request clarification when a question leaves the metric or date range unspecified. Once the scope is clear, it calls constrained tools that retrieve and summarize records belonging to the authenticated account.

The language model does not perform the underlying arithmetic. Tools produce structured evidence, and the answer includes cards that expose the relevant sources and values. A fine-tuned Qwen3 Writer then explains that evidence. In one observed local Kubernetes run, a question about a seven-day resting-heart-rate window returned an increase of one beat per minute, together with two source cards. The explanation and the supporting records can be inspected independently.

This separation also helped us find an interaction bug. A question about change within one date window had been treated as a comparison between two periods, causing an unnecessary follow-up question. Fixing the routing distinction improved the interaction without changing the Writer weights. It was a reminder that an apparent “model problem” can originate in application logic before generation even starts.

Performance required the same discipline. We instrumented both the application and model-serving boundaries. Application spans measure elapsed request work, while inference-server metrics describe generation stages where supported. Those measurements answer different questions: a network round trip includes more than decoding, and time to first token is not interchangeable with pure prompt processing. The same backend reporting supports both browser and iOS clients.

We also tested the assumption that switching serving frameworks would automatically make the application faster. On the same L4 GPU, six measured serial questions had a median end-to-end time of 15.761 seconds with vLLM and 8.535 seconds with Ollama. Both configurations produced accepted answers. However, vLLM used a BF16 base plus LoRA, while Ollama used quantized Q4 models, including a merged Writer. Templates and context settings also differed. This comparison supports retaining our tested Ollama configuration; it does not establish a universal ranking of the frameworks.

![Measured median question latency on one L4, with min-max whiskers and configuration differences](assets/l4-serving-comparison.png)

Deployment introduced a different class of correctness problems. A limiter held in one Python process would multiply an account's allowance when the API gained replicas. We replaced that assumption in Kubernetes with a PostgreSQL-backed sliding window. Twenty-four concurrent test requests across four limiter instances, with an allowance of three, admitted exactly three requests. Restarting an instance did not reset the shared allowance.

A temporary GKE deployment then verified public HTTPS, a synthetic browser session, permitted service connections, and blocked database access from the frontend. Scaling from two replicas to three, one, and back to two preserved account identity and the database volume. A deliberately bad image exercised rollback. Regional L4 stockouts prevented cloud model serving, so we recorded the unavailable-model response rather than claiming successful cloud answers. Real Writer questions passed locally. We removed the temporary cloud infrastructure after testing; ongoing public availability and automatic cloud delivery remain unfinished.

For the machine-learning workflow, we added a versioned promotion gate after preprocessing, training, and comparison. Validation users determine whether a reconciliation candidate meets accuracy, interval-calibration, missing-data, and subgroup requirements. Missing metrics, non-finite values, unverifiable provenance, and smoke runs are rejected. Accepted output must bind model bytes to hashes and a specific data split. Test-set results remain reporting evidence rather than a way to choose the winning window.

The most useful lesson has been to treat every confident claim as something that needs an observable boundary. A readable answer needs evidence. A faster server needs measurements. A successful release needs a working request after deployment. A model promotion needs a recorded decision that can also say no. Building those checks has made HealthOps easier to explain, test, and improve.
