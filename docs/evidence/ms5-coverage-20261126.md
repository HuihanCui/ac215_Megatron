# Milestone 5 coverage inventory — 2026-11-26

Latest locally observed service snapshots, replacing the initial MS5 inventory. These are
local suite measurements. Commit `4f77d1f` subsequently passed all 17 jobs in
[CI run 45902977466](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45902977466). Every
service enforces at least 70% line coverage; no modules were excluded to reach the threshold.
Training ran in Linux because the local macOS Torch/LightGBM combination conflicts in OpenMP.

| Service | Passing tests | Line coverage | Missing / executable lines |
| --- | ---: | ---: | ---: |
| api-service | 856 | 94.81% | 247 / 4759 |
| data-collector | 9 | 92.61% | 13 / 176 |
| data-processor | 27 | 99.62% | 1 / 266 |
| data-synthesizer | 24 | 97.81% | 18 / 822 |
| synthea-generator | 6 | 98.37% | 2 / 123 |
| ml-workflow | 37 | 88.02% | 29 / 242 |
| model-training | 167 | 79.68% | 640 / 3149 |
| web-frontend | 45 | 99.31% | 1 / 145 |

Additional checks: 119 repository-policy/release tests, five JavaScript domain tests, and an
earlier 14-test Chromium suite. Web coverage above measures gateway unit tests, not browser
coverage. API tests include database-backed synthetic integration; tests do not use personal
records. The one-command local real Step 32 check also passed after the latest image rebuild,
returning two cards and a complete generated answer in 47.983 seconds of API processing.

## Remaining line gaps

The functions below contain uncovered executable lines, not necessarily wholly untested
functions. This inventory uses coverage JSON and current source AST ranges. Module-level gaps
include imports and CLI entry guards. Line coverage is not proof of cloud authorization,
concurrent capacity, GPU training, clinical accuracy or a successful deployed release.

### api-service

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `healthops/assistant/cards.py` | 5 | `_comparison_cards`, `_day_row`, `_decimal`, `build_cards` |
| `healthops/assistant/claims.py` | 15 | `_calendar_date`, `_verify_reconciliation`, `verify_claim` |
| `healthops/assistant/context.py` | 3 | `compact_messages` |
| `healthops/assistant/contracts.py` | 2 | `AskRequest.continuation_pair` |
| `healthops/assistant/duration_checks.py` | 5 | `checked_duration_text.check`, `checked_duration_text`, `seconds_values` |
| `healthops/assistant/evidence_facts.py` | 6 | `daily_facts`, `date_text`, `enriched_packet.dates`, `enriched_packet`, `reconciliation_facts` |
| `healthops/assistant/guards.py` | 9 | `scope_error` |
| `healthops/assistant/limits.py` | 1 | `RateLimiter.retry_after_seconds` |
| `healthops/assistant/model.py` | 10 | `OllamaChatModel.complete`, `OllamaChatModel.to_native_messages`, `ScriptedChatModel.complete`, `model_timeout`, `parse_chat_completion`, `parse_ollama_chat` |
| `healthops/assistant/narrative.py` | 5 | `packet`, `parse_draft`, `qualifications` |
| `healthops/assistant/narrative_checks.py` | 1 | `numeric_diagnostic` |
| `healthops/assistant/numeric.py` | 5 | `_collect`, `check` |
| `healthops/assistant/orchestrator.py` | 14 | `Assistant._build_graph.model_node`, `Assistant._build_graph.narrate_node`, `Assistant._build_graph.tools_node`, `Assistant._build_graph` |
| `healthops/assistant/output_format.py` | 6 | `_seconds_values.add`, `_seconds_values`, `format_answer.prose.exact_seconds`, `format_answer.prose`, `format_answer`, `latest_user_text` |
| `healthops/assistant/reference_safety.py` | 2 | `reference_allowed` |
| `healthops/assistant/routed.py` | 3 | `RoutedAssistant.ask` |
| `healthops/assistant/routing.py` | 13 | `resolve_window`, `route` |
| `healthops/assistant/toolbox.py` | 17 | `ToolSpec.schema.inline`, `ToolSpec.schema`, `Toolbox.execute`, `_compact_period_comparison`, `has_usable_data` |
| `healthops/cli.py` | 10 | `_write_token`, `create_user`, `main`, module-level statements |
| `healthops/connections.py` | 7 | `callback`, `disconnect`, `sync` |
| `healthops/connectors/google_health.py` | 12 | `_pick`, `map_hrv`, `map_resting_heart_rate`, `map_sleep`, `new_state`, `sync_window` |
| `healthops/db.py` | 1 | `build_engine` |
| `healthops/knowledge/embeddings.py` | 4 | `OllamaEmbedder.embed` |
| `healthops/knowledge/text.py` | 12 | `extract`, `passages_from_pdf` |
| `healthops/main.py` | 4 | `build_assistant`, `create_app.assistant_ask`, `create_app.history`, `create_app` |
| `healthops/reconciliation/model.py` | 3 | `TransformerPredictor.__init__`, `TransformerPredictor.predict` |
| `healthops/reconciliation/validate.py` | 2 | `validate`, module-level statements |
| `healthops/synthetic_import.py` | 23 | `apply_import`, `main`, `prepare`, `provision`, `select_users`, `verify_source`, module-level statements |
| `healthops/tools/daily_summary.py` | 1 | `summarize_day` |
| `healthops/tools/local_days.py` | 2 | `local_midnight` |
| `healthops/tools/period_comparison.py` | 2 | `_cumulative_day_value`, `_point_day_value` |
| `healthops/tools/queries.py` | 3 | `availability_rows` |
| `healthops/tools/reconcile.py` | 1 | `reconcile_tool` |
| `healthops/web_demo.py` | 38 | `ensure_credentials`, `initialize`, `main`, module-level statements |

### data-collector

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `collector/cli.py` | 1 | module-level statements |
| `collector/versioning.py` | 12 | `already_built`, `check_version`, `config_dir`, `config_hashes`, `env_versions`, `input_reference`, `load_config`, `read_manifest` |

### data-processor

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `processor/cli.py` | 1 | module-level statements |

### data-synthesizer

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `synthesizer/calibrate.py` | 1 | `fitbit_missingness` |
| `synthesizer/cli.py` | 7 | `main`, module-level statements |
| `synthesizer/observe.py` | 2 | `Rows.add`, `Rows.frame` |
| `synthesizer/schema.py` | 3 | `iso_utc`, `validate` |
| `synthesizer/versioning.py` | 5 | `already_built`, `check_version`, `read_manifest` |

### synthea-generator

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `generator/cli.py` | 1 | module-level statements |
| `generator/versioning.py` | 1 | `env_versions` |

### ml-workflow

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `pipeline/artifacts.py` | 11 | `main`, `read_bundle`, module-level statements |
| `pipeline/pipeline.py` | 1 | `build_pipeline` |
| `pipeline/profiles.py` | 1 | module-level CLI entry guard |
| `pipeline/submit.py` | 1 | module-level statements |
| `pipeline/trigger.py` | 15 | `main`, `newest_dataset`, module-level statements |

### model-training

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `training/champion.py` | 3 | `re_evaluate` |
| `training/compare.py` | 4 | `load_runs`, `main`, module-level statements |
| `training/data.py` | 1 | `build_daily` |
| `training/diffusion_model.py` | 4 | `DiffusionModel.fit` |
| `training/evaluate.py` | 5 | `attribution` |
| `training/lightgbm_model.py` | 1 | `LightGBMModel.fit` |
| `training/promotion.py` | 6 | `promote`, module-level statements |
| `training/tracking.py` | 10 | `Tracker.artifact`, `Tracker.summary`, `Tracker.table` |
| `training/train.py` | 4 | `git_commit`, `main`, module-level statements |
| `training/transformer_model.py` | 3 | `TransformerModel.fit` |
| `writer_dpo/checkpoint_state.py` | 14 | `inspect_checkpoint`, `main`, `state_checks`, module-level statements |
| `writer_dpo/cloud.py` | 13 | `artifact_files`, `fetch_manifest`, `finalize_results`, `main.interrupted`, `main`, `safe_file`, module-level statements |
| `writer_dpo/contract_v2.py` | 68 | `_allowed`, `_dates`, `_load_trace`, `answer_warnings`, `check_isolation`, `check_packet`, `export_bundle`, `inspect`, `load_isolation`, `main`, `reconciliation`, `validate_row`, `verify_provenance`, module-level statements |
| `writer_dpo/data.py` | 49 | `export_bundle`, `inspect`, `main`, `pair`, `validate_row`, `verify_capture`, module-level statements |
| `writer_dpo/evidence_facts.py` | 22 | `daily_facts`, `date_text`, `enriched_packet.dates`, `enriched_packet`, `number`, `reconciliation_facts` |
| `writer_dpo/launch.py` | 78 | `bounded_run`, `configuration`, `main`, `preflight_data`, `verify_bundle`, `verify_nemo`, module-level statements |
| `writer_dpo/nemo_entry.py` | 2 | `main.setup`, `main`, module-level statements |
| `writer_dpo/output_format.py` | 12 | `_seconds_values.add`, `_seconds_values`, `format_answer.dates`, `format_answer.prose.exact_seconds`, `format_answer.prose`, `format_answer`, `latest_user_text` |
| `writer_dpo/posttrain.py` | 123 | `cloud_run`, `gpu_stage`, `load_replays`, `main`, module-level statements |
| `writer_dpo/presentation.py` | 7 | `duration_text`, `presentation_packet`, `provider_name` |
| `writer_dpo/registry.py` | 92 | `GoogleRegistry.__init__`, `GoogleRegistry.blob`, `GoogleRegistry.claim`, `GoogleRegistry.location`, `GoogleRegistry.put_once`, `GoogleRegistry.request`, `GoogleRegistry.vertex`, `finalize`, `initialize`, `main`, `optional_get`, `policy_for`, `prepare_release`, `register`, `reviewed_document`, `select`, `training_receipt`, `write_once`, module-level statements |
| `writer_dpo/registry_replay.py` | 51 | `main`, `replay_inputs`, `run`, module-level statements |
| `writer_dpo/restore.py` | 6 | `run_restore_check`, `snapshot` |
| `writer_dpo/snapshot.py` | 23 | `main`, `verify_snapshot`, module-level statements |
| `writer_dpo/tracking.py` | 18 | `inject_wandb_secret`, `logger_config`, `runtime_record` |
| `writer_dpo/vertex.py` | 21 | `job_spec`, `main`, module-level statements |

### web-frontend

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `web/main.py` | 1 | `create_app.read_credential`, `create_app` |


Follow-up release commit `5f12a00` passed all 17 jobs in both
[push CI 45905462986](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45905462986) and
[PR CI 45905469370](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45905469370).
These branch checks do not establish a main-branch cloud deployment.
