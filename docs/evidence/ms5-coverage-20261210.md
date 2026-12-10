# Milestone 5 coverage inventory — 2026-12-10

Observed GitHub Actions reports for milestone5 `8232779`,
[CI 48611313946](https://github.com/HuihanCui/ac215_Megatron/actions/runs/48611313946).
All 18 jobs passed. The tables below use downloaded JSON coverage reports and JUnit XML
from this exact run, rather than mixing local runs with a later CI result. Every backend
service enforces a 70% line threshold. No modules were removed to raise these values.

| Service | Passed | Skipped | Line coverage | Missing / executable lines |
| --- | ---: | ---: | ---: | ---: |
| api-service | 1043 | 136 | 92.99% | 482 / 6874 |
| data-collector | 9 | 0 | 92.61% | 13 / 176 |
| data-processor | 27 | 0 | 99.62% | 1 / 266 |
| data-synthesizer | 38 | 0 | 97.89% | 23 / 1088 |
| ml-workflow | 52 | 0 | 89.79% | 29 / 284 |
| model-training | 175 | 0 | 80.05% | 635 / 3183 |
| synthea-generator | 6 | 0 | 98.37% | 2 / 123 |
| web-frontend | 60 | 0 | 96.77% | 7 / 217 |

The 136 API skips are the 133 live-model cases (`Live model opt-in`: conditional analyses,
journal tool banks, multilingual journeys and workout-metric journeys, which run in the separate
live evaluation that gates each release), two macOS-only Swift execution checks and a
pandas-dependent architecture-parity check. CI runs the parity suite separately with pandas
installed; that step passed. The Linux coverage run does not execute Swift. Web coverage is
gateway coverage, not browser JavaScript coverage.

The same CI includes the repository-tool suite (`scripts/tests`), eight JavaScript domain tests
and 23 real browser journeys against an isolated synthetic database. Browser model answers in CI
are controlled test responses.

## Report identity and limitations

CI exports `coverage.json` as well as XML and HTML for each service. JSON preserves
`training/data.py` versus `writer_dpo/data.py` and the two `tracking.py` files; the multi-source
XML report flattens same-named files, so it must not be used to choose a source module when
annotating missing functions. The aggregate coverage calculation is unchanged.

The following functions have at least one uncovered executable line; they are not necessarily
entirely untested. Names come from coverage.py function data for the exact source revision.
"module-level statements" denotes lines outside any function. Parent and nested function ranges
can overlap, so function entries must not be summed as distinct missing lines.

These are test-suite measurements, not evidence of cloud federation, GPU performance,
production concurrency, clinical validity or automatic deployment. Raw reports are archived
locally; GitHub artifacts have a 14-day retention window. The public aggregate inventory
preserves the reviewable gaps after artifact expiry. The previous inventory
([2026-11-26](ms5-coverage-20261126.md)) is kept for comparison.

## api-service

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `healthops/assistant/cards.py` | 5 | `_decimal`, `_day_row`, `build_cards`, `_comparison_cards` |
| `healthops/assistant/claims.py` | 14 | `_calendar_date`, `verify_claim`, `_verify_reconciliation` |
| `healthops/assistant/conditional.py` | 32 | `AnalysisTools.awrap_tool_call`, `analyze`, `analyze.lookup_reference`, `analyze.paired_records` |
| `healthops/assistant/context.py` | 3 | `compact_messages` |
| `healthops/assistant/contracts.py` | 2 | `AskRequest.continuation_pair` |
| `healthops/assistant/conversations.py` | 1 | `close_pending` |
| `healthops/assistant/duration_checks.py` | 5 | `seconds_values`, `checked_duration_text.check` |
| `healthops/assistant/evidence_facts.py` | 6 | `date_text`, `daily_facts`, `reconciliation_facts`, `enriched_packet.dates` |
| `healthops/assistant/guards.py` | 9 | `scope_error` |
| `healthops/assistant/journal_intake.py` | 27 | `classify`, `parse_call`, `handle_journal`, `handle_journal.read_metric` |
| `healthops/assistant/limits.py` | 1 | `RateLimiter.retry_after_seconds` |
| `healthops/assistant/model.py` | 10 | `model_timeout`, `parse_chat_completion`, `ScriptedChatModel.complete`, `OllamaChatModel.to_native_messages`, `OllamaChatModel.complete`, `parse_ollama_chat` |
| `healthops/assistant/narrative.py` | 4 | `packet`, `parse_draft`, `qualifications` |
| `healthops/assistant/narrative_checks.py` | 1 | `numeric_diagnostic` |
| `healthops/assistant/numeric.py` | 5 | `_collect`, `check` |
| `healthops/assistant/orchestrator.py` | 22 | `Assistant.ask`, `Assistant._build_graph.model_node`, `Assistant._build_graph.tools_node`, `Assistant._build_graph.narrate_node` |
| `healthops/assistant/output_format.py` | 6 | `latest_user_text`, `_seconds_values`, `_seconds_values.add`, `format_answer.prose.exact_seconds` |
| `healthops/assistant/paired.py` | 14 | `pair_cards`, `explain_pairs` |
| `healthops/assistant/providers.py` | 4 | `_vertex` |
| `healthops/assistant/public_knowledge.py` | 9 | `lookup` |
| `healthops/assistant/reference_safety.py` | 2 | `reference_allowed` |
| `healthops/assistant/routed.py` | 23 | `RoutedAssistant.ask`, `RoutedAssistant.ask.intake`, `RoutedAssistant.ask.execute` |
| `healthops/assistant/routing.py` | 18 | `resolve_window`, `structured_summary`, `route` |
| `healthops/assistant/short_path.py` | 27 | `daily_sentence`, `execute`, `project_reference` |
| `healthops/assistant/toolbox.py` | 11 | `lookup_reference_tool`, `ToolSpec.schema.inline`, `has_usable_data`, `Toolbox.execute` |
| `healthops/assistant/vertex.py` | 10 | `VertexChatModel.__init__`, `VertexChatModel._auth_headers` |
| `healthops/assistant/workout_metrics.py` | 7 | `sleep_series`, `analyze_workout_metric` |
| `healthops/auth.py` | 6 | `visitor_owner` |
| `healthops/cli.py` | 10 | `create_user`, `_write_token`, `main`, module-level statements |
| `healthops/connections.py` | 7 | `callback`, `sync`, `disconnect` |
| `healthops/connectors/google_health.py` | 12 | `_pick`, `map_resting_heart_rate`, `map_hrv`, `map_sleep`, `sync_window`, `new_state` |
| `healthops/db.py` | 1 | `build_engine` |
| `healthops/demo_artifacts.py` | 9 | `download_url`, `install`, `prepare`, module-level statements |
| `healthops/demo_data.py` | 1 | `today` |
| `healthops/journal.py` | 30 | `workout_regions`, `Entry.check_activity`, `save`, `journal_question`, `daily_question`, `recorded_days`, `resolve_exercise`, `parse_report`, `journal_turn` |
| `healthops/knowledge/embeddings.py` | 4 | `OllamaEmbedder.embed` |
| `healthops/knowledge/project_sources.py` | 1 | `project_source` |
| `healthops/knowledge/resolution.py` | 3 | `resolve_scope`, `focused_excerpt` |
| `healthops/knowledge/text.py` | 12 | `passages_from_pdf`, `extract` |
| `healthops/main.py` | 3 | `create_app.me`, `create_app.history`, `create_app.assistant_ask` |
| `healthops/mcp_oauth.py` | 8 | `Provider.exchange_authorization_code`, `Provider.load_refresh_token`, `Provider.exchange_refresh_token`, `Provider.load_access_token`, `consent_router.pending`, `consent_router.decide`, `owner_of` |
| `healthops/mcp_server.py` | 18 | `_identity`, `BearerUser.__call__`, `build.run`, `build.availability`, `build.period_comparison`, `build.reconcile_devices`, `build.lookup_reference`, `build.verify_claim`, `build.log_journal_entries`, `build.delete_journal_entry`, `build.ask_healthops` |
| `healthops/reconciliation/model.py` | 3 | `TransformerPredictor.__init__`, `TransformerPredictor.predict` |
| `healthops/reconciliation/validate.py` | 2 | `validate`, module-level statements |
| `healthops/synthetic_import.py` | 23 | `verify_source`, `select_users`, `prepare`, `provision`, `apply_import`, `main`, module-level statements |
| `healthops/tools/availability.py` | 2 | `availability_tool` |
| `healthops/tools/daily_summary.py` | 1 | `summarize_day` |
| `healthops/tools/local_days.py` | 2 | `local_midnight` |
| `healthops/tools/period_comparison.py` | 2 | `_point_day_value`, `_cumulative_day_value` |
| `healthops/tools/queries.py` | 3 | `availability_rows` |
| `healthops/tools/reconcile.py` | 1 | `reconcile_tool` |
| `healthops/tracing.py` | 2 | `configure` |
| `healthops/web_demo.py` | 38 | `ensure_credentials`, `initialize`, `main`, module-level statements |

## data-collector

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `collector/cli.py` | 1 | module-level statements |
| `collector/versioning.py` | 12 | `config_dir`, `check_version`, `env_versions`, `config_hashes`, `load_config`, `read_manifest`, `already_built`, `input_reference` |

## data-processor

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `processor/cli.py` | 1 | module-level statements |

## data-synthesizer

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `synthesizer/calibrate.py` | 1 | `fitbit_missingness` |
| `synthesizer/check_endpoint.py` | 2 | `main`, module-level statements |
| `synthesizer/cli.py` | 4 | `main`, module-level statements |
| `synthesizer/observe.py` | 2 | `Rows.add`, `Rows.frame` |
| `synthesizer/report.py` | 5 | `observed_days`, `main`, module-level statements |
| `synthesizer/schema.py` | 3 | `validate`, `iso_utc` |
| `synthesizer/trajectory.py` | 1 | `simulate` |
| `synthesizer/versioning.py` | 5 | `check_version`, `read_manifest`, `already_built` |

## ml-workflow

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `pipeline/artifacts.py` | 11 | `read_bundle`, `main`, module-level statements |
| `pipeline/pipeline.py` | 1 | `build_pipeline` |
| `pipeline/profiles.py` | 1 | module-level statements |
| `pipeline/submit.py` | 1 | module-level statements |
| `pipeline/trigger.py` | 15 | `registered_datasets`, `main`, module-level statements |

## model-training

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `training/champion.py` | 3 | `re_evaluate` |
| `training/compare.py` | 4 | `load_runs`, `main`, module-level statements |
| `training/data.py` | 1 | `_build_daily` |
| `training/diffusion_model.py` | 4 | `DiffusionModel.fit` |
| `training/lightgbm_model.py` | 1 | `LightGBMModel.fit` |
| `training/promotion.py` | 6 | `promote`, module-level statements |
| `training/tracking.py` | 10 | `Tracker.summary`, `Tracker.table`, `Tracker.artifact` |
| `training/train.py` | 4 | `git_commit`, `main`, module-level statements |
| `training/transformer_model.py` | 3 | `TransformerModel.fit` |
| `writer_dpo/checkpoint_state.py` | 14 | `state_checks`, `inspect_checkpoint`, `main`, module-level statements |
| `writer_dpo/cloud.py` | 13 | `artifact_files`, `safe_file`, `fetch_manifest`, `finalize_results`, `main`, `main.interrupted`, module-level statements |
| `writer_dpo/contract_v2.py` | 68 | `_dates`, `reconciliation`, `check_packet`, `_allowed`, `answer_warnings`, `load_isolation`, `check_isolation`, `_load_trace`, `verify_provenance`, `validate_row`, `inspect`, `export_bundle`, `main`, module-level statements |
| `writer_dpo/data.py` | 49 | `pair`, `validate_row`, `verify_capture`, `inspect`, `export_bundle`, `main`, module-level statements |
| `writer_dpo/evidence_facts.py` | 22 | `date_text`, `number`, `daily_facts`, `reconciliation_facts`, `enriched_packet`, `enriched_packet.dates` |
| `writer_dpo/launch.py` | 78 | `verify_nemo`, `verify_bundle`, `configuration`, `preflight_data`, `bounded_run`, `main`, module-level statements |
| `writer_dpo/nemo_entry.py` | 2 | `main.setup`, module-level statements |
| `writer_dpo/output_format.py` | 12 | `latest_user_text`, `_seconds_values`, `_seconds_values.add`, `format_answer.dates`, `format_answer.prose.exact_seconds` |
| `writer_dpo/posttrain.py` | 123 | `load_replays`, `gpu_stage`, `cloud_run`, `main`, module-level statements |
| `writer_dpo/presentation.py` | 7 | `provider_name`, `duration_text`, `presentation_packet` |
| `writer_dpo/registry.py` | 92 | `write_once`, `reviewed_document`, `initialize`, `policy_for`, `training_receipt`, `select`, `prepare_release`, `GoogleRegistry.__init__`, `GoogleRegistry.request`, `GoogleRegistry.vertex`, `GoogleRegistry.location`, `GoogleRegistry.blob`, `GoogleRegistry.put_once`, `GoogleRegistry.claim`, `optional_get`, `register`, `finalize`, `main`, module-level statements |
| `writer_dpo/registry_replay.py` | 51 | `replay_inputs`, `run`, `main`, module-level statements |
| `writer_dpo/restore.py` | 6 | `snapshot`, `run_restore_check` |
| `writer_dpo/snapshot.py` | 23 | `verify_snapshot`, `main`, module-level statements |
| `writer_dpo/tracking.py` | 18 | `logger_config`, `inject_wandb_secret`, `runtime_record` |
| `writer_dpo/vertex.py` | 21 | `job_spec`, `main`, module-level statements |

## synthea-generator

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `generator/cli.py` | 1 | module-level statements |
| `generator/versioning.py` | 1 | `env_versions` |

## web-frontend

| Module | Missing lines | Functions with uncovered lines |
| --- | ---: | --- |
| `web/main.py` | 7 | `create_app.read_credential`, `create_app.demo_config`, `create_app.agent` |
