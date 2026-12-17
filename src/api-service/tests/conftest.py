import json
import os
import secrets
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from eval.stage_timings import stage_timings
from healthops.auth import hash_token
from healthops.config import Settings
from healthops.db import build_engine
from healthops.main import create_app
from healthops.models import ApiToken, User

# The live evaluation's model, chosen by the environment so the same cases run on any backend.
# Default: Vertex Gemini 3.5 Flash-Lite, the model of the committed baseline.
LIVE_BACKEND = os.getenv("HEALTHOPS_EVAL_MODEL_BACKEND", "vertex")
LIVE_MODEL_READY = bool(
    os.getenv("HEALTHOPS_EVAL_VERTEX_PROJECT")
    if LIVE_BACKEND == "vertex"
    else os.getenv("HEALTHOPS_EVAL_MODEL_BASE_URL")
)
live_model = pytest.mark.skipif(not LIVE_MODEL_READY, reason="Live model opt-in")


def live_model_settings():
    """Settings for the model under evaluation, always on the model-led pipeline."""
    values = dict(
        assistant_model_backend=LIVE_BACKEND,
        assistant_model_name=os.getenv("HEALTHOPS_EVAL_MODEL_NAME", "google/gemini-3.5-flash-lite"),
        assistant_structured_routing=True,
    )
    if LIVE_BACKEND == "vertex":
        values["vertex_project"] = os.environ["HEALTHOPS_EVAL_VERTEX_PROJECT"]
    else:
        values["assistant_model_base_url"] = os.environ["HEALTHOPS_EVAL_MODEL_BASE_URL"]
    if thinking := os.getenv("HEALTHOPS_EVAL_MODEL_THINKING"):
        values["assistant_thinking"] = thinking == "true"
    return values


@pytest.fixture
def record():
    path = Path(__file__).resolve().parents[1] / "examples/observations.synthetic.json"
    return json.loads(path.read_text())["observations"][0]


@pytest.fixture(scope="session")
def database_url():
    url = os.environ.get("HEALTHOPS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Use docker compose --profile test run --rm test for real PostgreSQL tests.")
    if make_url(url).database != "healthops_test":
        pytest.fail("Refusing integration tests: dedicated database must be named healthops_test.")
    return url


@pytest.fixture(scope="session")
def migrated_database(database_url):
    # Migrate using the same Alembic path as deployment, not Base.metadata.create_all().
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HEALTHOPS_DATABASE_URL", database_url)
        patch.setenv("HEALTHOPS_ENVIRONMENT", "local")
        command.upgrade(Config("alembic.ini"), "head")
    yield database_url


@pytest.fixture
def engine(migrated_database):
    instance = build_engine(migrated_database)
    yield instance
    instance.dispose()


@pytest.fixture
def credentials(engine):
    # New isolated users per test; no truncation or deletion of any existing database.
    headers = []
    for name in ("synthetic-alice", "synthetic-bob"):
        raw = secrets.token_urlsafe(32)
        with Session(engine) as session:
            user = User(display_name=name)
            session.add(user)
            session.flush()
            session.add(
                ApiToken(
                    user_id=user.id,
                    token_hash=hash_token(raw),
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                )
            )
            session.commit()
        headers.append({"Authorization": f"Bearer {raw}"})
    return headers


@pytest.fixture
def client(migrated_database):
    settings = Settings(database_url=migrated_database, environment="local")
    with TestClient(create_app(settings)) as instance:
        yield instance


class LiveEvaluation:
    """Per-case record for the live evaluation: request latencies and model tokens.

    Live tests post through ``ask``. When HEALTHOPS_EVAL_RESULTS names a file, each live case
    appends one JSON line there (id, group, passed, latency_s, tokens) for eval/stats.py.
    """

    def __init__(self):
        self.case_id = self.group = None
        self.latencies = []
        self.stage_timings = []
        self.http_errors = []
        self.writer_outcomes = []
        self.prompt_tokens = self.completion_tokens = 0

    def case(self, case_id, group):
        self.case_id, self.group = case_id, group

    def ask(self, client, headers, payload):
        started = time.perf_counter()
        response = client.post("/v1/assistant/ask", headers=headers, json=payload)
        self.latencies.append(round(time.perf_counter() - started, 4))
        body = response.json() if response.status_code == 200 else {}
        self.stage_timings.append(stage_timings(response.status_code, body))
        if response.status_code == 200:
            # A passing task can still have a failed writer or a repaired first draft.
            self.writer_outcomes.append(
                {
                    key: body.get(key)
                    for key in (
                        "narrative_status",
                        "narrative_reason",
                        "narrative_check_reason",
                        "narrative_edit_attempted",
                    )
                }
            )
            for span in (body.get("timing") or {}).get("spans", []):
                self.prompt_tokens += span.get("prompt_tokens") or 0
                self.completion_tokens += span.get("completion_tokens") or 0
        else:
            self.http_errors.append(f"{response.status_code} {response.text[:300]}")
        return response


@pytest.fixture
def live_eval(request):
    recorder = LiveEvaluation()
    request.node.live_evaluation = recorder
    return recorder


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    recorder = getattr(item, "live_evaluation", None)
    path = os.environ.get("HEALTHOPS_EVAL_RESULTS")
    if not (path and recorder and recorder.case_id and report.when == "call"):
        return
    row = dict(
        id=recorder.case_id,
        group=recorder.group,
        passed=report.passed,
        latency_s=recorder.latencies,
        stage_timings=recorder.stage_timings,
        writer_outcomes=recorder.writer_outcomes,
        prompt_tokens=recorder.prompt_tokens,
        completion_tokens=recorder.completion_tokens,
        http_errors=recorder.http_errors or None,
        failure=report.longreprtext[-800:] if report.failed else None,
    )
    with open(path, "a", encoding="utf-8") as results:
        results.write(json.dumps(row, ensure_ascii=False) + "\n")
