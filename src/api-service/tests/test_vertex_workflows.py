from types import SimpleNamespace

from healthops.assistant.paired import pair_cards
from healthops.assistant.short_path import daily_sentence


def series(metric, values, unit):
    rows = [
        SimpleNamespace(
            date=f"2026-11-{day:02d}",
            value=value,
            display=f"{float(value):g} {unit}" if value is not None else "No data",
            quality="none" if value is None else "value",
            kind="daily_summary",
        )
        for day, value in enumerate(values, 1)
    ]
    return SimpleNamespace(
        kind="daily_table",
        metric=metric,
        provider="google_health",
        unit=unit,
        rows=rows,
        evidence_id=metric,
    )


def test_same_source_pairs_keep_zero_and_drop_missing():
    hrv = series("hrv_rmssd", [0, 2, 3, None, 5, 6, 7, 8], "ms")
    sleep = series("sleep_duration", [0, 2, 3, 4, 5, 6, 7, 8], "s")
    (result,) = pair_cards([hrv, sleep])
    assert len(result["points"]) == 7
    assert result["points"][0]["y"] == 0
    assert result["r"] == 1
    sleep.provider = "healthkit"
    assert pair_cards([hrv, sleep]) == []


def test_daily_summary_uses_actual_endpoints():
    card = series("resting_heart_rate", [None, "52.000000", "65", "59.000000"], "bpm")
    assert "52 bpm (2026-11-02) to 59 bpm (2026-11-04), change +7 bpm" in daily_sentence(card)


def test_daily_summary_reports_observed_peak_and_addresses_sleeper():
    card = series("hrv_rmssd", [38, None, 46, 26], "ms")
    assert "46 ms on 2026-11-03" in daily_sentence(card)
    card = series("sleep_duration", [21600, 28800, 25200], "s")
    for row, hours in zip(card.rows, (6, 8, 7)):
        row.display = f"{hours} h ({row.value} s)"
    assert daily_sentence(card).startswith("You have been sleeping between 6 h and 8 h")
    assert "longest recorded sleep was on 2026-11-02" in daily_sentence(card)


def test_agent_uses_only_scoped_tools(monkeypatch):
    import asyncio

    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage

    from healthops.assistant import paired

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            assert {t.name for t in tools} == {
                "paired_records",
            }
            return self

    fake = Model(
        responses=[
            AIMessage(content="", tool_calls=[dict(name="paired_records", args={}, id="test")]),
            AIMessage(content="done"),
        ]
    )
    monkeypatch.setattr(paired, "ChatGoogleGenerativeAI", lambda **kw: fake)
    monkeypatch.setattr(
        paired,
        "build_cards",
        lambda _: [
            series("hrv_rmssd", list(range(8)), "ms"),
            series("sleep_duration", list(range(8)), "s"),
        ],
    )
    core = SimpleNamespace(
        settings=SimpleNamespace(
            max_tool_calls=6, vertex_project="local", vertex_location="global"
        ),
        model=SimpleNamespace(info=SimpleNamespace(name="test")),
    )
    state = SimpleNamespace(evidence=[], records=[], request_spec=SimpleNamespace(baseline=None))
    asyncio.run(paired.explain_pairs(core, state))
    assert state.paired_analysis["agent_status"] == "completed"
    assert "+1" in state.answer or "1.00" in state.answer


def test_starter_questions_resolve_window_without_a_model():
    from datetime import date

    from healthops.assistant.routing import structured_summary
    from healthops.assistant.time_semantics import resolve

    semantics = resolve("America/New_York", date(2026, 12, 1))
    for question, days in (
        ("How did my resting heart rate change over the past 7 days?", 7),
        ("How have my sleep duration and steps varied over the past 15 days?", 15),
        ("Was my HRV RMSSD related to my sleep duration over the past 30 days?", 30),
    ):
        spec = structured_summary([{"role": "user", "content": question}], semantics)
        assert (spec.window.end_date - spec.window.start_date).days + 1 == days
        assert not spec.unresolved_fields


def test_sparse_pairs_estimate_only_with_observed_variation():
    sleep = series("sleep_duration", [3600, None, 7200, None, 10800], "s")
    for values, expected in (([23, 99, 24, 99, 25], 1), ([23] * 5, None)):
        (result,) = pair_cards([series("hrv_rmssd", values, "ms"), sleep])
        assert len(result["points"]) == 3
        assert result["r"] == expected


def test_next_day_pairing_preserves_both_dates_and_excludes_duplicates():
    sleep = series("sleep_duration", [3600, 0, None, 7200], "s")
    steps = series("steps", [500, 100, 200, 300], "count")
    steps.rows.append(steps.rows[1])
    (result,) = pair_cards([steps, sleep], next_day=True)
    assert result["x_metric"] == "sleep_duration"
    assert result["x_days"] == 3
    assert result["points"] == [dict(date="2026-11-02", y_date="2026-11-03", x=0, y=200)]
    assert result["r"] is None


def test_pairing_does_not_mix_sources_or_fill_disjoint_days():
    first = series("steps", [None, 10], "count")
    second = series("heart_rate", [60, None], "bpm")
    (result,) = pair_cards([first, second])
    assert result["points"] == []
    second.provider = "healthkit"
    assert pair_cards([first, second]) == []


def test_public_lookup_uses_only_generic_topic_and_returns_resolved_source(monkeypatch):
    import asyncio

    import httpx

    from healthops.assistant import public_knowledge as public

    seen = []

    def reply(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "1": {
                            "title": "Circadian rhythm",
                            "extract": "A circadian rhythm repeats roughly daily.",
                        }
                    }
                }
            },
        )

    client = httpx.AsyncClient
    monkeypatch.setattr(
        public.httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(reply), **kwargs),
    )
    public.CACHE.clear()
    assert asyncio.run(public.search_wikipedia("my steps 8000"))["status"] == "no_match"
    assert not seen
    source = asyncio.run(public.search_wikipedia("circadian rhythm"))
    assert source["url"] == "https://en.wikipedia.org/wiki/Circadian_rhythm"
    assert source["status"] == "used"
    assert seen[0].url.params["gsrsearch"] == "circadian rhythm"
    assert asyncio.run(public.search_wikipedia("circadian rhythm")) == source
    assert len(seen) == 1
    public.CACHE.clear()


def test_guidance_needs_live_support_and_network_failures_are_distinct(monkeypatch):
    import asyncio

    import httpx

    from healthops.assistant import public_knowledge as public

    status = 200

    def reply(request):
        assert str(request.url) == public.SLEEP
        return httpx.Response(status, text="<html>Unrelated passage</html>")

    client = httpx.AsyncClient
    monkeypatch.setattr(
        public.httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(reply), **kwargs),
    )
    assert asyncio.run(public.lookup("sleep hygiene", "guidance"))["status"] == "no_match"
    status = 429
    assert asyncio.run(public.lookup("sleep hygiene", "guidance"))["status"] == "unavailable"
