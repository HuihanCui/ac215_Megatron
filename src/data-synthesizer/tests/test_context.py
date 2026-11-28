"""LLM context generation with the model replaced by fakes: caching (also from threads),
replay mode, schemas, validation, per-user schedules with exclusion, the concurrent scheduler,
and the pipeline with a scripted LLM. No model is contacted."""

import json
import threading
from pathlib import Path

import httpx
import pandas as pd
import pytest
import yaml
from fakes import CONFIGS, edit_config, prepare_data_root, scripted_llm, scripted_schedule, set_env

from synthesizer import cli, context
from synthesizer.context import ContextError, LLMClient

CFG = yaml.safe_load((CONFIGS / "context_generation.yaml").read_text())
SCHEMA = CFG["schema"]
FIELDS_SAMPLE = {
    "sex": "F",
    "conditions": "none",
    "medications": "none",
    "start_weekday": "Monday",
    "exercise_days_per_week": 2.0,
}
GOOD_CONTEXT = {
    "stress": "high",
    "workout": "rest",
    "travel": False,
    "illness": True,
    "subjective_fatigue": 8,
}


def llm(tmp_path, backend="ollama", cache=None, **overrides):
    cfg = {**CFG["llm"], "backend": backend, **overrides}
    return LLMClient(
        "http://llm.test/", cfg, cache if cache is not None else {}, tmp_path / "c.jsonl"
    )


class FakeHTTP:
    """Stands in for httpx.get / httpx.post; serves a scripted answer and records calls."""

    def __init__(self, tags=(), reply="{}", status=200):
        self.tags, self.reply, self.status, self.posts = tags, reply, status, []
        self.served, self.gets, self.denied = [], [], None

    def get(self, url, timeout, headers=None):
        self.gets.append((url, headers, timeout))
        if self.status != 200:
            raise httpx.ConnectError("down")
        if self.denied:
            request = httpx.Request("GET", url)
            raise httpx.HTTPStatusError(
                "denied", request=request, response=httpx.Response(self.denied, request=request)
            )
        if "/api/tags" in url:
            body = {"models": [{"name": n} for n in self.tags]}
        else:
            body = {"data": [{"id": n} for n in self.served]}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    def post(self, url, json, timeout, headers=None):
        self.posts.append((url, json, headers))
        payload = (
            {"message": {"content": self.reply}}
            if "/api/chat" in url
            else {"choices": [{"message": {"content": self.reply}}]}
        )
        return httpx.Response(self.status, json=payload, request=httpx.Request("POST", url))


@pytest.fixture
def http(monkeypatch):
    fake = FakeHTTP()
    monkeypatch.setattr(context.httpx, "get", fake.get)
    monkeypatch.setattr(context.httpx, "post", fake.post)
    return fake


def test_unavailable_reason_checks_the_backend_once(tmp_path, http):
    http.tags = ["qwen3:4b:latest"]
    assert llm(tmp_path, backend="ollama", model="qwen3:4b").unavailable_reason() is None
    http.tags = ["other:latest"]
    assert "is not pulled" in llm(tmp_path, model="qwen3:4b").unavailable_reason()
    http.served = ["Qwen/Qwen3-4B-Instruct-2507"]
    served = llm(tmp_path, backend="openai_compatible", model="Qwen/Qwen3-4B-Instruct-2507")
    assert served.unavailable_reason() is None
    other = llm(tmp_path, backend="openai_compatible", model="Qwen/Qwen3-8B")
    assert "is not served" in other.unavailable_reason()
    http.status = 503
    assert "unreachable (ConnectError)" in llm(tmp_path).unavailable_reason()
    http.status, http.denied = 200, 401
    assert "HTTP 401 (check CONTEXT_LLM_API_KEY)" in other.unavailable_reason()


def test_api_key_goes_in_the_bearer_header_and_probe_timeout_is_configurable(tmp_path, http):
    http.served = ["m"]
    http.reply = json.dumps({"ok": 1})
    client = LLMClient(
        "http://llm.test",
        {**CFG["llm"], "backend": "openai_compatible", "model": "m", "probe_timeout_seconds": 3},
        {},
        tmp_path / "c.jsonl",
        api_key="secret",
    )
    assert client.unavailable_reason() is None
    assert client.complete_json("sys", "user", {"type": "object"}) == {"ok": 1}
    assert http.gets == [("http://llm.test/v1/models", {"Authorization": "Bearer secret"}, 3)]
    assert http.posts[0][2] == {"Authorization": "Bearer secret"}
    assert "secret" not in (tmp_path / "c.jsonl").read_text()
    assert llm(tmp_path).headers == {}  # no key, no header


def test_complete_json_caches_by_prompt_and_replays_without_a_request(tmp_path, http):
    http.reply = json.dumps({"ok": 1})
    client = llm(tmp_path, thinking=False)
    assert client.complete_json("sys", "user", {"type": "object"}) == {"ok": 1}
    assert client.complete_json("sys", "user", {"type": "object"}) == {"ok": 1}
    assert len(http.posts) == 1
    url, body, _ = http.posts[0]
    assert url.endswith("/api/chat") and body["think"] is False
    assert body["format"] == {"type": "object"} and body["options"]["temperature"] == 0.7
    cached = [json.loads(line) for line in (tmp_path / "c.jsonl").read_text().splitlines()]
    assert len(cached) == 1 and cached[0]["response"] == http.reply
    # A fresh client with the same cache file never calls the model.
    replay = llm(tmp_path, cache=context.load_cache(tmp_path / "c.jsonl"))
    assert replay.complete_json("sys", "user", {"type": "object"}) == {"ok": 1}
    assert len(http.posts) == 1


def test_openai_compatible_request_shape_and_backend_errors(tmp_path, http):
    http.reply = "not json"
    client = llm(tmp_path, backend="openai_compatible", thinking=False)
    with pytest.raises(ContextError, match="not JSON"):
        client.complete_json("sys", "user", {"type": "object"})
    url, body, _ = http.posts[0]
    assert url.endswith("/v1/chat/completions")
    assert body["response_format"]["type"] == "json_schema" and body["max_tokens"] == 3000
    assert body["chat_template_kwargs"] == {"enable_thinking": False}  # Qwen3 switch
    assert body["temperature"] == 0.7 and body["model"] == CFG["llm"]["model"]
    http.reply = "{}"
    llm(tmp_path, backend="openai_compatible", thinking=None).complete_json("s", "u", None)
    assert "chat_template_kwargs" not in http.posts[1][1]
    assert http.posts[1][1]["response_format"] == {"type": "json_object"}
    with pytest.raises(ValueError, match="unknown LLM backend"):
        llm(tmp_path, backend="other")._request("s", "u", None)


def test_schemas_follow_the_configured_enums_and_bounds():
    ctx = context.context_json_schema(SCHEMA)
    assert ctx["properties"]["stress"]["enum"] == ["low", "medium", "high"]
    assert ctx["properties"]["subjective_fatigue"] == {
        "type": "integer",
        "minimum": 0,
        "maximum": 10,
    }
    schedule = context.schedule_json_schema(CFG)
    item = schedule["properties"]["events"]["items"]
    assert item["properties"]["start_day"]["maximum"] == context.MAX_START_DAY
    assert item["additionalProperties"] is False
    assert schedule["properties"]["events"]["maxItems"] == CFG["per_user"]["max_events"]
    assert schedule["required"] == ["events"]
    assert context.schedule_json_schema(CFG) == schedule  # identical for every user


def test_cache_writes_from_many_threads_stay_consistent(tmp_path, http):
    """64 threads ask 64 distinct prompts at once: every answer is cached exactly once and the
    cache file stays one valid JSON line per answer (the lock around dict and file)."""
    http.reply = json.dumps({"ok": 1})
    client = llm(tmp_path)
    threads = [
        threading.Thread(target=client.complete_json, args=("sys", f"user {i}", None))
        for i in range(64)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    lines = (tmp_path / "c.jsonl").read_text().splitlines()
    assert len(lines) == 64 and len(client.cache) == 64 and len(http.posts) == 64
    assert {json.loads(line)["key"] for line in lines} == set(client.cache)


def test_replay_only_client_serves_the_cache_and_refuses_new_requests(tmp_path, http):
    http.reply = json.dumps({"ok": 1})
    warm = llm(tmp_path)
    warm.complete_json("sys", "known", None)
    replay = LLMClient("http://llm.test", warm.cfg, dict(warm.cache), tmp_path / "r.jsonl")
    replay.replay_only = True
    assert replay.complete_json("sys", "known", None) == {"ok": 1}
    with pytest.raises(ContextError, match="model is offline"):
        replay.complete_json("sys", "unknown", None)
    assert len(http.posts) == 1 and not (tmp_path / "r.jsonl").exists()


@pytest.mark.parametrize(
    "bad",
    [
        {**GOOD_CONTEXT, "extra": 1},
        {**GOOD_CONTEXT, "stress": "extreme"},
        {**GOOD_CONTEXT, "travel": "yes"},
        {**GOOD_CONTEXT, "subjective_fatigue": 11},
        {**GOOD_CONTEXT, "subjective_fatigue": 3.5},
        "not a dict",
    ],
)
def test_validate_context_rejects_values_outside_the_schema(bad):
    with pytest.raises(ContextError):
        context.validate_context(bad, SCHEMA)
    assert context.validate_context(GOOD_CONTEXT, SCHEMA) == GOOD_CONTEXT


def test_validate_template_normalises_names_and_rejects_bad_fields():
    template = context.validate_template(
        {"name": " Long Trip ", "duration_days": 3, "context": GOOD_CONTEXT}, SCHEMA
    )
    assert template["name"] == "long_trip" and template["description"] == ""
    for bad in (
        {"duration_days": 3, "context": GOOD_CONTEXT},
        {"name": "x", "duration_days": 99, "context": GOOD_CONTEXT},
        {"name": "x", "duration_days": 2, "context": {**GOOD_CONTEXT, "stress": "x"}},
    ):
        with pytest.raises(ContextError):
            context.validate_template(bad, SCHEMA)
    # The committed few-shot examples all pass.
    assert [context.validate_template(t, SCHEMA)["name"] for t in CFG["seed_library"]][0] == (
        "hard_workout"
    )


class ScriptedClient:
    """Answers complete_json from a list; raises what the list says."""

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def complete_json(self, system, user, schema=None):
        self.calls.append((system, user))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def event(start_day, name, duration_days, context=GOOD_CONTEXT):
    return {
        "start_day": start_day,
        "name": name,
        "duration_days": duration_days,
        "context": context,
    }


FIELDS = {
    "age": 40,
    "sex": "F",
    "conditions": "none",
    "medications": "none",
    "start_weekday": "Monday",
    "exercise_days_per_week": 2.0,
}
EXAMPLES = ["hard_workout", "rest_day"]


def test_per_user_schedule_retries_then_returns_sorted_events():
    good = {"events": [event(9, "Exam Week", 3), event(1, "rest_day", 1)]}
    client = ScriptedClient(
        [{"events": [event(40, "x", 1)]}, {"events": "oops"}, good, {"events": "unused"}]
    )
    events = context.per_user_schedule(client, CFG, FIELDS, 30, EXAMPLES)
    assert [e["start_day"] for e in events] == [1, 9]
    assert events[1]["name"] == "exam_week" and events[1]["source"] == "llm_per_user"
    assert "(Attempt 3.)" in client.calls[2][0]
    assert "hard_workout, rest_day" in client.calls[0][1]  # the few-shot names in the prompt


def test_per_user_schedule_gives_up_after_max_attempts():
    assert CFG["llm"]["max_attempts"] == 5
    always_bad = ScriptedClient([KeyError("events")] * 5 + [{"events": []}])
    with pytest.raises(ContextError, match="no valid schedule after 5 attempts"):
        context.per_user_schedule(always_bad, CFG, FIELDS, 30, EXAMPLES)
    assert len(always_bad.calls) == 5  # the valid sixth answer is never requested
    offline = ScriptedClient([httpx.ConnectError("down")] * 5)
    with pytest.raises(ContextError, match="after 5 attempts: down"):
        context.per_user_schedule(offline, CFG, FIELDS, 30, EXAMPLES)


class PerUserClient:
    """Answers by user: fails for ids in `bad`, records the threads that served requests."""

    def __init__(self, bad=()):
        self.bad, self.threads, self.lock = set(bad), set(), threading.Lock()

    def complete_json(self, system, user, schema=None):
        with self.lock:
            self.threads.add(threading.get_ident())
        age = int(user.split("age ")[1].split(",")[0])
        if age in self.bad:
            raise ContextError("bad answer")
        return {"events": [event(0, f"user_{age}", 1)]}


def test_schedule_users_runs_in_threads_and_reports_failures():
    client = PerUserClient(bad={3, 7})
    jobs = [(f"u{i}", {**FIELDS, "age": i}, 30) for i in range(20)]
    progress = []
    schedules, failures = context.schedule_users(
        client, CFG, jobs, EXAMPLES, workers=4, on_progress=lambda d, t: progress.append((d, t))
    )
    assert set(schedules) | set(failures) == {f"u{i}" for i in range(20)}
    assert set(failures) == {"u3", "u7"} and "after 5 attempts" in failures["u3"]
    assert schedules["u5"][0]["name"] == "user_5"
    assert progress[-1] == (20, 20) and len(progress) == 20  # every job with 20 jobs (step 1)
    assert len(client.threads) > 1  # requests were served from more than one thread
    serial, none = context.schedule_users(PerUserClient(), CFG, jobs[:2], EXAMPLES, workers=0)
    assert len(serial) == 2 and none == {}


def test_daily_context_respects_durations_and_precedence():
    days = context.daily_context(
        5,
        [event(1, "first", 3), event(2, "second", 5, {**GOOD_CONTEXT, "stress": "low"})],
        CFG["default_context"],
    )
    assert [d["event"] for d in days] == [None, "first", "first", "first", "second"]
    assert days[4]["stress"] == "low" and days[0] == {**CFG["default_context"], "event": None}


def test_llm_client_factory_handles_off_unreachable_and_replay(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setenv("CONTEXT_LLM_BASE_URL", "off")
    assert cli.llm_client(CFG, out) is None
    monkeypatch.setenv("CONTEXT_LLM_BASE_URL", "http://llm.test")
    monkeypatch.setenv("CONTEXT_LLM_API_KEY", " key ")
    monkeypatch.setattr(LLMClient, "unavailable_reason", lambda self: None)
    assert cli.llm_client(CFG, out).headers == {"Authorization": "Bearer key"}
    monkeypatch.delenv("CONTEXT_LLM_API_KEY")
    monkeypatch.setattr(LLMClient, "unavailable_reason", lambda self: "down")
    cfg = {**CFG, "llm": {**CFG["llm"], "reuse_cache_from": None}}
    assert cli.llm_client(cfg, out) is None  # unreachable and nothing cached
    (out / "llm_cache.jsonl").write_text(json.dumps({"key": "k", "response": "{}"}) + "\n")
    client = cli.llm_client(cfg, out)
    assert client.cache == {"k": "{}"} and client.replay_only  # replay from the cache
    monkeypatch.setattr(LLMClient, "unavailable_reason", lambda self: None)
    client = cli.llm_client(cfg, out)
    assert client.base_url == "http://llm.test" and not client.replay_only
    assert cli.llm_workers(CFG) == CFG["llm"]["concurrency"] == 64
    monkeypatch.setenv("CONTEXT_LLM_CONCURRENCY", "48")
    assert cli.llm_workers(CFG) == 48


def test_pipeline_stops_without_an_llm(tmp_path, monkeypatch):
    data, configs = prepare_data_root(tmp_path / "v")
    set_env(monkeypatch, data, configs, "synthetic-v0.9")
    monkeypatch.setenv("CONTEXT_LLM_BASE_URL", "off")
    assert cli.main() == 2
    assert not (data / "manifests" / "synthetic-v0.9.yaml").exists()


def test_pipeline_with_a_scripted_llm_schedules_every_user(tmp_path, monkeypatch):
    """End to end with the real cache, prompts and thread pool; only the HTTP request is
    replaced. Every user of every cohort gets a personal schedule; one user whose answers are
    always invalid is excluded, counted, and listed with the reason."""
    data, configs = prepare_data_root(tmp_path / "v", n_users=12)
    set_env(monkeypatch, data, configs, "synthetic-v0.9")
    edit_config(
        configs,
        "context_generation.yaml",
        lambda c: c["per_user"].update(max_excluded_fraction=0.6),
    )

    def answer(system, user, schema):
        if "age 66" in user:  # p3's profile: born 1960, reference date 2026
            return json.dumps({"events": "never valid"})
        return scripted_schedule(system, user, schema)

    requests = scripted_llm(monkeypatch, answer)
    monkeypatch.setenv("CONTEXT_LLM_CONCURRENCY", "3")
    assert cli.main() == 0
    out = data / "synthetic" / "synthetic-v0.9"
    users = pd.read_parquet(out / "users.parquet")
    excluded = json.loads((out / "excluded_users.json").read_text())
    assert 1 <= len(excluded) <= 7  # under the 60 % cap set above
    assert all("after 5 attempts" in reason for reason in excluded.values())
    assert len(users) + len(excluded) == 12 and not set(excluded) & set(users.user_id)
    assert set(users.cohort) == {"apple_watch_only", "fitbit_only", "paired"}
    assert (users["context_source"] == "llm_per_user").all()
    assert (users["age"] != 66).all() and len(excluded) == 12 - len(users)
    events = pd.read_parquet(out / "context_events.parquet")
    assert set(events["name"]) == {"exam_week", "rest_day"} and set(events.source) == {
        "llm_per_user"
    }
    assert set(events.user_id) == set(users.user_id)
    manifest = yaml.safe_load((data / "manifests" / "synthetic-v0.9.yaml").read_text())
    assert manifest["parameters"]["context_llm_concurrency"] == 3
    assert manifest["parameters"]["context_llm_model"] == CFG["llm"]["model"]
    assert manifest["stats"]["users"] == len(users)
    assert manifest["stats"]["users_excluded"] == len(excluded)
    assert manifest["stats"]["schedules_requested"] == 12
    assert manifest["stats"]["context_source_by_user"] == {"llm_per_user": len(users)}
    assert manifest["stats"]["users_by_cohort"] == users["cohort"].value_counts().to_dict()
    cached = (out / "llm_cache.jsonl").read_text().splitlines()
    assert len(cached) == len(requests)  # every distinct prompt was cached exactly once
    assert len(requests) == len(users) + 5 * len(excluded)  # 5 attempts per excluded user
    assert not (out / "context_library.json").exists()

    # The same version is finished: nothing is regenerated.
    assert cli.main() == 0 and len(requests) == len(cached)


def test_pipeline_stops_when_too_many_users_are_excluded(tmp_path, monkeypatch):
    data, configs = prepare_data_root(tmp_path / "v", n_users=12)
    set_env(monkeypatch, data, configs, "synthetic-v0.9")
    scripted_llm(monkeypatch, lambda system, user, schema: "{}")  # never a valid schedule
    assert cli.main() == 2
    out = data / "synthetic" / "synthetic-v0.9"
    assert len(json.loads((out / "excluded_users.json").read_text())) == 12
    assert not (data / "manifests" / "synthetic-v0.9.yaml").exists()


def test_pipeline_replays_a_cache_when_the_model_is_offline(tmp_path, monkeypatch):
    """A rerun of a version with the model down replays its own cache; a new version that
    reuses that cache (llm.reuse_cache_from) makes no request either."""
    data, configs = prepare_data_root(tmp_path / "v", n_users=10)
    set_env(monkeypatch, data, configs, "synthetic-v0.9")
    requests = scripted_llm(monkeypatch)
    assert cli.main() == 0 and len(requests) == 10
    edit_config(
        configs,
        "context_generation.yaml",
        lambda c: c["llm"].update(reuse_cache_from="synthetic-v0.9"),
    )
    monkeypatch.setenv("OUTPUT_DATA_VERSION", "synthetic-v1.0")
    monkeypatch.setattr(LLMClient, "unavailable_reason", lambda self: "down")
    assert cli.main() == 0 and len(requests) == 10
    manifest = yaml.safe_load((data / "manifests" / "synthetic-v1.0.yaml").read_text())
    assert manifest["parameters"]["context_llm_replay_only"] is True
    assert manifest["stats"]["users_excluded"] == 0
    old = pd.read_parquet(data / "synthetic/synthetic-v0.9/context_events.parquet")
    new = pd.read_parquet(data / "synthetic/synthetic-v1.0/context_events.parquet")
    pd.testing.assert_frame_equal(old, new)


def test_cache_file_stays_open_until_close_and_syncs_periodically(tmp_path, http, monkeypatch):
    """One append per new answer on an open stream (a bucket mount re-uploads the file on every
    close), an fsync every CACHE_SYNC_EVERY answers and on close; close is idempotent."""
    synced = []
    monkeypatch.setattr(context.os, "fsync", lambda fd: synced.append(fd))
    monkeypatch.setattr(context, "CACHE_SYNC_EVERY", 2)
    http.reply = json.dumps({"ok": 1})
    client = llm(tmp_path, thinking=False)
    assert client._stream is None
    client.complete_json("sys", "u1", None)
    stream = client._stream
    assert stream is not None and not stream.closed and synced == []
    client.complete_json("sys", "u2", None)
    assert len(synced) == 1  # second answer reached the sync threshold
    client.complete_json("sys", "u3", None)
    assert client._stream is stream  # never reopened
    lines = (tmp_path / "c.jsonl").read_text().splitlines()
    assert len(lines) == 3  # flushed after every answer
    client.close()
    assert stream.closed and len(synced) == 2 and client._stream is None
    client.close()  # no stream: nothing happens
    with llm(tmp_path, thinking=False, cache=context.load_cache(tmp_path / "c.jsonl")) as again:
        assert again.complete_json("sys", "u1", None) == {"ok": 1}
        assert again._stream is None  # cached answers open no file
    assert len(http.posts) == 3


def test_schedule_without_structured_output_and_over_long_answers(monkeypatch):
    """Plain JSON mode sends no schema; answers are validated and clipped to max_events."""
    requests = scripted_llm(monkeypatch)
    cfg = {**CFG, "llm": {**CFG["llm"], "structured_output": False}}
    client = LLMClient("http://llm.test", cfg["llm"], {}, Path("/nonexistent/c.jsonl"))
    events = context.per_user_schedule(client, cfg, {"age": 30, **FIELDS_SAMPLE}, 30, [])
    assert [e["name"] for e in events] == ["exam_week", "rest_day"]
    assert requests[0][2] is None  # no schema in the request

    def too_many(system, user, schema):
        items = [
            {"start_day": d, "name": f"e{d}", "duration_days": 1, "context": GOOD_CONTEXT}
            for d in range(20)
        ]
        return json.dumps({"events": items})

    scripted_llm(monkeypatch, too_many)
    fresh = LLMClient("http://llm.test", cfg["llm"], {}, Path("/nonexistent/c.jsonl"))
    events = context.per_user_schedule(fresh, cfg, {"age": 30, **FIELDS_SAMPLE}, 30, [])
    # 30 days: expected 2.0 * 30 / 7 = 8.6 events, cap = ceil(1.5 * 8.6) = 13 (< max_events 15)
    assert len(events) == 13 and [e["start_day"] for e in events] == list(range(13))

    scripted_llm(monkeypatch, lambda s, u, sc: json.dumps({"events": "no"}))
    fresh = LLMClient("http://llm.test", cfg["llm"], {}, Path("/nonexistent/c.jsonl"))
    with pytest.raises(ContextError, match="no events list"):
        context.per_user_schedule(fresh, cfg, {"age": 30, **FIELDS_SAMPLE}, 30, [])
