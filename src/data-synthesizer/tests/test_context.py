"""LLM context generation with the model replaced by fakes: caching, schemas, validation,
library and per-user schedules, and the pipeline with a scripted LLM. No model is contacted."""

import json

import httpx
import numpy as np
import pandas as pd
import pytest
import yaml
from fakes import CONFIGS, prepare_data_root, set_env

from synthesizer import cli, context
from synthesizer.context import ContextError, LLMClient

CFG = yaml.safe_load((CONFIGS / "context_generation.yaml").read_text())
SCHEMA = CFG["schema"]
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
    """Stands in for httpx.get / httpx.post; serves a scripted answer and records bodies."""

    def __init__(self, tags=(), reply="{}", status=200):
        self.tags, self.reply, self.status, self.posts = tags, reply, status, []

    def get(self, url, timeout):
        if self.status != 200:
            raise httpx.ConnectError("down")
        body = {"models": [{"name": n} for n in self.tags]} if "/api/tags" in url else {}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    def post(self, url, json, timeout):
        self.posts.append((url, json))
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
    assert llm(tmp_path, model="qwen3:4b").unavailable_reason() is None
    http.tags = ["other:latest"]
    assert "is not pulled" in llm(tmp_path, model="qwen3:4b").unavailable_reason()
    assert llm(tmp_path, backend="openai_compatible").unavailable_reason() is None
    http.status = 503
    assert "unreachable (ConnectError)" in llm(tmp_path).unavailable_reason()


def test_complete_json_caches_by_prompt_and_replays_without_a_request(tmp_path, http):
    http.reply = json.dumps({"ok": 1})
    client = llm(tmp_path, thinking=False)
    assert client.complete_json("sys", "user", {"type": "object"}) == {"ok": 1}
    assert client.complete_json("sys", "user", {"type": "object"}) == {"ok": 1}
    assert len(http.posts) == 1
    url, body = http.posts[0]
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
    client = llm(tmp_path, backend="openai_compatible")
    with pytest.raises(ContextError, match="not JSON"):
        client.complete_json("sys", "user", {"type": "object"})
    url, body = http.posts[0]
    assert url.endswith("/v1/chat/completions")
    assert body["response_format"]["type"] == "json_schema" and body["max_tokens"] == 3000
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
    library = context.library_json_schema(CFG)
    assert library["properties"]["templates"]["maxItems"] == CFG["library"]["batch_size"]
    schedule = context.schedule_json_schema(CFG, n_days=30, max_events=5)
    item = schedule["properties"]["events"]["items"]["properties"]
    assert item["start_day"]["maximum"] == 29 and schedule["properties"]["events"]["maxItems"] == 5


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
        {"name": " Long Trip ", "duration_days": 3, "weight": 2, "context": GOOD_CONTEXT},
        SCHEMA,
    )
    assert template["name"] == "long_trip" and template["description"] == ""
    for bad in (
        {"duration_days": 3, "weight": 2, "context": GOOD_CONTEXT},
        {"name": "x", "duration_days": 3, "weight": 0, "context": GOOD_CONTEXT},
        {"name": "x", "duration_days": 99, "weight": 1, "context": GOOD_CONTEXT},
    ):
        with pytest.raises(ContextError):
            context.validate_template(bad, SCHEMA)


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


def template(name, **fields):
    return {"name": name, "duration_days": 2, "weight": 1, "context": GOOD_CONTEXT, **fields}


def event(start_day, name, duration_days, context=GOOD_CONTEXT):
    return {
        "start_day": start_day,
        "name": name,
        "duration_days": duration_days,
        "context": context,
    }


def test_build_library_uses_the_seed_without_a_client_and_adds_llm_templates():
    seed, source = context.build_library(None, CFG)
    assert source == "seed_library" and len(seed) == len(CFG["seed_library"])
    cfg = {**CFG, "library": {"size": len(seed) + 2, "batch_size": 2}}
    client = ScriptedClient(
        [
            httpx.ConnectError("down"),  # a failed batch is logged and skipped
            {"templates": [template("Night Shift"), {"name": "broken"}]},  # one dropped
            {"templates": [template("hard_workout"), template("fever")]},  # one duplicate
        ]
    )
    library, source = context.build_library(client, cfg)
    assert source == "llm" and [t["name"] for t in library][-2:] == ["night_shift", "fever"]
    assert len(library) == len(seed) + 2


def test_build_library_reports_seed_when_the_llm_adds_nothing():
    cfg = {**CFG, "library": {"size": 9, "batch_size": 2}}
    client = ScriptedClient([{"templates": []}, {"nope": 1}])
    library, source = context.build_library(client, cfg)
    assert source == "seed_library" and len(library) == len(CFG["seed_library"])


def test_per_user_schedule_retries_then_returns_sorted_events():
    fields = {
        "age": 40,
        "sex": "F",
        "conditions": "none",
        "medications": "none",
        "start_weekday": "Monday",
        "exercise_days_per_week": 2.0,
    }
    good = {"events": [event(9, "Exam Week", 3), event(1, "rest_day", 1)]}
    client = ScriptedClient(
        [{"events": [event(40, "x", 1)]}, {"events": "oops"}, good, {"events": "unused"}]
    )
    events = context.per_user_schedule(client, CFG, fields, 30, CFG["seed_library"])
    assert [e["start_day"] for e in events] == [1, 9]
    assert events[1]["name"] == "exam_week" and events[1]["source"] == "llm_per_user"
    assert "(Attempt 3.)" in client.calls[2][0]
    always_bad = ScriptedClient([KeyError("events")] * CFG["llm"]["max_attempts"])
    with pytest.raises(ContextError, match="no valid schedule after 3 attempts"):
        context.per_user_schedule(always_bad, CFG, fields, 30, CFG["seed_library"])


def test_sample_events_and_daily_context_respect_durations_and_precedence():
    library = [template("a", duration_days=3, weight=1)]
    events = context.sample_events(np.random.default_rng(1), 60, library, CFG)
    assert events and all(e["source"] == "library" for e in events)
    starts = [e["start_day"] for e in events]
    assert all(b - a >= 3 for a, b in zip(starts, starts[1:]))  # no overlap while an event runs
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
    monkeypatch.setattr(LLMClient, "unavailable_reason", lambda self: "down")
    cfg = {**CFG, "llm": {**CFG["llm"], "reuse_cache_from": None}}
    assert cli.llm_client(cfg, out) is None  # unreachable and nothing cached
    (out / "llm_cache.jsonl").write_text(json.dumps({"key": "k", "response": "{}"}) + "\n")
    client = cli.llm_client(cfg, out)
    assert client is not None and client.cache == {"k": "{}"}  # replay from the cache
    monkeypatch.setattr(LLMClient, "unavailable_reason", lambda self: None)
    assert cli.llm_client(cfg, out).base_url == "http://llm.test"


def test_pipeline_with_a_scripted_llm_records_per_user_schedules(tmp_path, monkeypatch):
    """End to end with the real cache and prompts; only the HTTP request is replaced."""
    data, configs = prepare_data_root(tmp_path / "v", n_users=12)
    set_env(monkeypatch, data, configs, "synthetic-v0.9")
    monkeypatch.setenv("CONTEXT_LLM_BASE_URL", "http://llm.test")
    monkeypatch.setattr(LLMClient, "unavailable_reason", lambda self: None)
    requests = []

    def scripted(self, system, user, schema):
        requests.append(schema["properties"].keys())
        if "templates" in schema["properties"]:
            return json.dumps({"templates": [template("night_shift")]})
        n_days = schema["properties"]["events"]["items"]["properties"]["start_day"]["maximum"] + 1
        return json.dumps({"events": [event(0, "exam_week", 2), event(n_days - 1, "rest_day", 1)]})

    monkeypatch.setattr(LLMClient, "_request", scripted)
    assert cli.main() == 0
    out = data / "synthetic" / "synthetic-v0.9"
    users = pd.read_parquet(out / "users.parquet")
    paired = users[users["cohort"] == "paired"]
    assert len(paired) > 0 and (paired["context_source"] == "llm_per_user").all()
    assert (users[users["cohort"] != "paired"]["context_source"] == "llm").all()
    events = pd.read_parquet(out / "context_events.parquet")
    assert set(events[events["source"] == "llm_per_user"]["name"]) == {"exam_week", "rest_day"}
    library = json.loads((out / "context_library.json").read_text())
    assert "night_shift" in {t["name"] for t in library}
    manifest = yaml.safe_load((data / "manifests" / "synthetic-v0.9.yaml").read_text())
    assert manifest["parameters"]["context_llm_enabled"] is True
    assert manifest["stats"]["context_source_by_user"]["llm_per_user"] == len(paired)
    cached = (out / "llm_cache.jsonl").read_text().splitlines()
    assert len(cached) == len(requests)  # every distinct prompt was cached exactly once
