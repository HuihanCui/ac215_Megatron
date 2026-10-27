# API Service

FastAPI + PostgreSQL ingestion of canonical health observations, three deterministic history
tools, the single-turn assistant and the Google Health connector. Runs on port 8000.

| Path | Contents |
|---|---|
| `healthops/` | Python package: routes (`main.py`), schemas, models, repository, auth, tools, assistant, connectors, operator CLI |
| `migrations/`, `alembic.ini` | Service-owned PostgreSQL schema history |
| `tests/` | Unit tests and real-PostgreSQL integration tests |
| `examples/` | Synthetic request and tool response examples |
| `eval/` | Synthetic assistant evaluation sets, rubric, history generator, observed results |
| `scripts/` | Local smoke test, assistant evaluation, synthetic seeding |

From the repository root: `docker compose up -d --build api` (database, migration, API).
Host commands run in this folder, e.g. `uv run pytest -q`. Contracts and run instructions are
in the root `README.md` and `docs/api-contract.md`.

The optional `synthetic` extra adds the operator cohort importer (`healthops.synthetic_import`)
and its parquet dependencies. Run `make synthetic-import` from the root or preview with
`uv run --extra synthetic python -m healthops.synthetic_import --help` in this folder.
See [synthetic import](../../docs/synthetic-import.md) for dry-run, identity mapping, replay,
local credentials and authenticated HTTP verification. API-only images omit the extra.

For the three-account diagnostic evaluation snapshot and deterministic gold preparation, see
[cohort baseline preparation](../../docs/cohort-baseline.md). Model evaluation has not run as
part of this preparation step.
