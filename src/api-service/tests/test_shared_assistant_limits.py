"""Shared admission tested on the isolated PostgreSQL database, never SQLite."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from healthops.assistant.limits import PostgresRateLimiter
from healthops.assistant.model import ModelTurn, ScriptedChatModel
from healthops.config import Settings
from healthops.main import create_app
from healthops.models import AssistantRateWindow, User


@pytest.fixture
def shared(engine):
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as session:
        user = User(display_name="synthetic-rate-test")
        session.add(user)
        session.flush()
        user_id = user.id
    return factory, user_id


def test_concurrent_replicas_share_one_cap_and_restart_preserves_it(shared):
    factory, user_id = shared
    replicas = [PostgresRateLimiter(3, factory) for _ in range(4)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        accepted = list(pool.map(lambda i: replicas[i % 4].allow(user_id), range(24)))
    assert sum(accepted) == 3
    restarted = PostgresRateLimiter(3, factory)
    assert not restarted.allow(user_id)
    assert 1 <= restarted.retry_after_seconds(user_id) <= 60
    with factory() as session:
        assert len(session.get(AssistantRateWindow, user_id).admitted_at) == 3


def test_window_expires_without_cross_user_interference(shared):
    factory, user_id = shared
    limiter = PostgresRateLimiter(1, factory)
    assert limiter.retry_after_seconds(uuid4()) == 1
    assert limiter.allow(user_id)
    assert not limiter.allow(user_id)
    with factory.begin() as session:
        other = User(display_name="synthetic-independent-rate-test")
        session.add(other)
        session.flush()
        other_id = other.id
        now = session.scalar(select(func.clock_timestamp()))
        session.get(AssistantRateWindow, user_id).admitted_at = [now - timedelta(seconds=61)]
    assert limiter.allow(other_id)
    assert limiter.retry_after_seconds(user_id) == 1
    assert limiter.allow(user_id)
    assert not limiter.allow(other_id)
    with factory.begin() as session:
        window = session.get(AssistantRateWindow, user_id)
        assert len(window.admitted_at) == 1
        window.admitted_at = []
    assert limiter.retry_after_seconds(user_id) == 1


def test_shared_store_cannot_disable_the_limit():
    with pytest.raises(ValueError, match="positive"):
        PostgresRateLimiter(0, None)


def test_http_replicas_reject_before_model_and_storage_failure_is_sanitized(
    migrated_database, credentials, monkeypatch
):
    settings = Settings(
        database_url=migrated_database,
        assistant_rate_limit_backend="postgres",
        assistant_rate_limit_per_minute=1,
    )
    first = create_app(settings, chat_model=ScriptedChatModel([ModelTurn(text="hello")]))
    second = create_app(settings, chat_model=ScriptedChatModel([]))
    question = {"question": "hi", "timezone": "America/New_York"}
    with TestClient(first) as a, TestClient(second) as b:
        assert a.post("/v1/assistant/ask", headers=credentials[0], json=question).status_code == 200
        rejected = b.post("/v1/assistant/ask", headers=credentials[0], json=question)
        assert rejected.status_code == 429
        assert 1 <= int(rejected.headers["Retry-After"]) <= 60

        def unavailable(user_id):
            raise OperationalError(
                "private query", {"token": "do-not-return"}, Exception("offline")
            )

        monkeypatch.setattr(second.state.assistant_limiter, "allow", unavailable)
        failed = b.post("/v1/assistant/ask", headers=credentials[0], json=question)
        assert failed.status_code == 503
        assert failed.json() == {"detail": "Storage temporarily unavailable."}
