"""Per-user sliding-window limits, with a shared PostgreSQL store for replicas.

Memory mode preserves single-process local development. PostgreSQL mode serializes
admission for one authenticated user across API processes; it never holds a database
connection during inference. Stored timestamps are bounded by the configured minute cap.
"""

import math
import threading
import time
from collections import deque
from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from healthops.models import AssistantRateWindow


class RateLimiter:
    def __init__(self, per_minute: int, clock=time.monotonic):
        self.per_minute = per_minute
        self._clock = clock
        self._lock = threading.Lock()
        self._events: dict[UUID, deque[float]] = {}

    def allow(self, user_id: UUID) -> bool:
        """Records the request and returns False when the user exceeded the minute window."""
        if self.per_minute <= 0:
            return True
        now = self._clock()
        with self._lock:
            events = self._events.setdefault(user_id, deque())
            while events and now - events[0] >= 60.0:
                events.popleft()
            if len(events) >= self.per_minute:
                return False
            events.append(now)
            return True

    def retry_after_seconds(self, user_id: UUID) -> int:
        with self._lock:
            events = self._events.get(user_id)
            if not events:
                return 1
            return max(1, int(60.0 - (self._clock() - events[0])) + 1)


class PostgresRateLimiter:
    """Atomic admission across replicas using a row lock and the database clock.

    One row per user, with at most one minute of admitted request timestamps. Rejected
    requests do not extend the window. Database failures propagate, never fail open.
    """

    def __init__(self, per_minute: int, session_factory):
        if per_minute <= 0:
            raise ValueError("Shared assistant rate limit must be positive.")
        self.per_minute = per_minute
        self._session_factory = session_factory

    def allow(self, user_id: UUID) -> bool:
        with self._session_factory.begin() as session:
            session.execute(
                insert(AssistantRateWindow)
                .values(user_id=user_id, admitted_at=[])
                .on_conflict_do_nothing(index_elements=["user_id"])
            )
            window = session.execute(
                select(AssistantRateWindow)
                .where(AssistantRateWindow.user_id == user_id)
                .with_for_update()
            ).scalar_one()
            # Read after acquiring the lock: transaction start time can be stale after waiting.
            now = session.scalar(select(func.clock_timestamp()))
            recent = [value for value in window.admitted_at if value > now - timedelta(seconds=60)]
            allowed = len(recent) < self.per_minute
            if allowed:
                recent.append(now)
            window.admitted_at = recent
            return allowed

    def retry_after_seconds(self, user_id: UUID) -> int:
        with self._session_factory() as session:
            window = session.get(AssistantRateWindow, user_id)
            if window is None or not window.admitted_at:
                return 1
            now = session.scalar(select(func.clock_timestamp()))
            return max(
                1,
                math.ceil((min(window.admitted_at) + timedelta(seconds=60) - now).total_seconds()),
            )
