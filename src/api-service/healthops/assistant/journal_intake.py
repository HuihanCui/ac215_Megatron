"""Classify the current utterance before any journal mutation."""

import asyncio
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal
from uuid import uuid4, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from healthops.assistant.model import ModelError, capabilities, openapi_subset
from healthops.assistant.routing import METRIC_ALIASES, quoted_window, resolve_window
from healthops.assistant.workout_metrics import analyze_workout_metric
from healthops.journal import (
    EXERCISES,
    MUSCLE_NAMES,
    REGIONS,
    Entry,
    journal_answer,
    journal_turn,
    query_journal,
)
from healthops.timing import model_call
from healthops.tools.local_days import ToolInputError


class ProposedEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["workout", "meal"]
    day: date
    date_text: str
    note: str = Field(min_length=1, max_length=2000)
    activity: str
    duration_text: str


class JournalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["log", "other", "clarify", "undo", "correct"] = Field(
        description="log for self-reported eating or exercise, undo to remove the entry just"
        " saved, correct to replace the exercise just saved, other for unrelated turns,"
        " clarify for ambiguous reports"
    )
    language: Literal["en", "zh", "es", "it", "fr"]
    events: list[ProposedEvent] = Field(max_length=32)


class JournalDay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: date
    date_text: str
    followup_text: str = Field(default="", description="Verbatim additional non-journal question")
    definition_topic: str = Field(
        default="",
        max_length=65,
        description="Only for a second clause asking for a public definition: "
        "generic English concept without personal details.",
    )
    followup_period: Literal["independent", "day", "week_comparison"] = "independent"
    kind: Literal["workout", "meal", "all"] = Field(
        description="Use workout for any specific exercise, meal for food, all for both categories."
    )
    language: Literal["en", "zh", "es", "it", "fr"]


@dataclass
class JournalWithFollowup:
    rows: list
    answer: str
    question: str
    definition_topic: str
    inherited_day: date | None


class WorkoutMetricQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["en", "zh", "es", "it", "fr"]
    date_text: str
    workout_text: str = Field(description="Quote only the actual exercise, muscle or workout name")
    metric_text: str
    activity: str = Field(
        description="Workout ID, muscle region, or unknown for an uncatalogued movement"
    )
    metric: Literal[
        "sleep_duration",
        "steps",
        "heart_rate",
        "resting_heart_rate",
        "hrv",
        "hrv_rmssd",
        "hrv_sdnn",
        "active_energy",
        "exercise_duration",
    ]
    day_offset: int = Field(ge=0, le=1, description="1 only for an explicit next-day request")

    later_bedtime_text: str = Field(description="Exact follow-up excerpt, or empty if absent.")


def function(name, description, schema):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": openapi_subset(schema),
        },
    }


def intake_tools():
    schema = JournalDecision.model_json_schema()
    event = schema.pop("$defs")["ProposedEvent"]
    event["properties"]["activity"]["enum"] = list(REGIONS)
    schema["properties"]["events"]["items"] = event
    workout = WorkoutMetricQuery.model_json_schema()
    workout["properties"]["activity"]["enum"] = sorted(REGIONS.keys() | MUSCLE_NAMES.keys())
    return [
        function(
            "read_workout_metric",
            "Read wearable measurements on dates selected from the visitor’s logged workouts.",
            workout,
        ),
        function("classify_journal_turn", "Route this turn or propose entries.", schema),
        function(
            "read_journal_day",
            "List one day's saved workouts and/or meals.",
            JournalDay.model_json_schema(),
        ),
    ]


async def classify(model, question, clock, message_id):
    prompt = f"""Call exactly one function. Handle colloquial English, Chinese,
Spanish, Italian and French. Today's local date is {clock.today} ({clock.today:%A}),
yesterday was {clock.yesterday}. A statement that the speaker ate food or exercised is a
request to save it. Call classify_journal_turn with intent=log and at least one event.
A single food without a workout, or a single workout without a meal, is sufficient. No
explicit logging verb, portion size, duration or equipment is needed. An unfamiliar activity
reported in the past is still a workout log with activity=unknown. For example, "Had
toast at breakfast" is a meal log, while "Should I have toast?" is an advice question.
Decide what selects the dates. If the question names a calendar period and a wearable
measurement but NO exercise, choose other (even if it says recorded, logged or tracked).
If it asks for a wearable value on the day(s) of a named exercise, that exercise selects
the dates. Always use the workout-metric function even when the request has two sentences.
The date_text is the search period alone, excluding the part describing the workout.
For a question about a wearable metric on dates selected by a logged workout, use
read_workout_metric for any exercise and supported metric. This includes nights following a
workout, workout-day steps and next-day HRV. Quote date, workout and metric phrases verbatim.
Map exact movements to the logging catalog. Use a muscle ID for a body-area query,
back_training or leg_training for a whole back/leg day, general_workout only for all workouts.
For an unknown movement quote only the movement name, excluding day/session qualifiers.
For unspecified HRV use hrv. A request
for usual levels uses the 14 days before the window. Use other for an explicit alternative
baseline, unrelated follow-ups, or multiple distinct requested metrics. An optional later
bedtime follow-up applies only to sleep. This query never writes to the journal.
For a question about meals or workouts logged on
a specific day, call read_journal_day and quote its date phrase exactly (including contractions).
If the same request also asks a wearable or knowledge question, use read_journal_day and copy
that additional clause to followup_text. An anaphoric date in that clause refers to the
requested journal date, even when there are zero matching entries. Use followup_period
day, for its calendar week versus the preceding week use week_comparison, otherwise independent.
Quantitative exercise duration readings are device measurements unless explicitly asking about
manually logged sessions. This tool only reads self-reported meals and workout entries.
For other questions about wearable measurements (heart rate, steps, sleep, energy, HRV),
comparisons and educational questions, use classify_journal_turn with intent=other and events=[].
Words like "recorded" and a date also occur in device questions. Only choose read_journal_day
when the user is asking for meal or exercise entries from the journal.
For other messages call classify_journal_turn. A request to take back or delete the entry
just saved is undo, with no events. A request to change the exercise just saved into another
one is correct, with exactly one workout event for the replacement exercise: note copies its
words verbatim, day is today and date_text and duration_text are empty. A new activity added
alongside the saved one is a log, not a correction. A question, hypothetical, negation,
plan, advice request or clarification selection is other, with no events.
For an ambiguous mixed write request or unclear time that prevents accurate logging,
choose clarify, no events.
For a pure log, events is an array of objects. Each object has all six fields:
kind, day (YYYY-MM-DD), date_text, note, activity, duration_text.
Use one object per workout or meal. Copy note VERBATIM as a contiguous
excerpt of the original message covering the action or food, including ALL named target muscles
and any adjacent quantity or duration. Leave date words outside note when possible;
for "Squat yesterday", note is "Squat" and date_text is "yesterday".
Copy verbatim date_text and workout duration_text, using
empty strings when absent. Resolve the local date from its phrase; repeat date_text for events
sharing a date. If none was given use today. Never invent food, dates, durations or sets.
Select an activity ID from the catalog by meaning, using unknown for meals and unmapped exercises.
Use leg_training or back_training for a general leg or back session. When a movement is
specified, select its specific catalog ID (e.g. lat_pulldown) over its broad body area.
Do not add an extra general workout for the same movement.
Use a continuous exact substring even for implied eating verbs. Preserve spelling, accents,
punctuation and capitalization; never expand a shorthand or supply a missing verb.
Do not log content quoted as an example, third-party activities or unsupported languages."""
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": question}]
    tools = intake_tools()
    for attempt in range(2):
        try:
            turn = await model_call(
                model,
                messages,
                tools,
                "journal_intake",
                require_tool=capabilities(model).required_tool_choice,
            )
        except ModelError as exc:
            if attempt or str(exc) not in {
                "model server returned HTTP 429",
                "model server returned HTTP 500",
                "model server returned HTTP 502",
                "model server returned HTTP 503",
                "model server returned HTTP 504",
            }:
                raise
            await asyncio.sleep(0.5)
            continue
        try:
            if len(turn.tool_calls) != 1:
                raise ValueError("Select one function")
            return parse_call(turn.tool_calls[0], question, clock, message_id)
        except ValueError as exc:
            if attempt:
                raise ModelError("Journal classification did not pass validation.") from exc
            messages[0] = {
                "role": "system",
                "content": prompt
                + "\nYour previous extraction was invalid. Check intent, local dates, catalog IDs "
                "and exact excerpts before calling one function. A wearable question without "
                "an explicit workout anchor is other. For a workout read, quote the window alone. "
                "For a write, events must contain JSON "
                "objects with kind, day, date_text, note, activity and duration_text, never "
                "strings. Use an empty string when a duration or date phrase is absent.",
            }


def parse_call(call, question, clock, message_id):
    if call.name == "read_workout_metric":
        query = WorkoutMetricQuery.model_validate_json(call.arguments_json)
        # A model can select this read tool for an ordinary calendar-based question.
        # Without a workout anchor, keep the request on the normal read-only Q&A route.
        anchor = query.workout_text.strip().casefold()
        if (
            not anchor
            or anchor in query.metric_text.casefold()
            or anchor in query.date_text.casefold()
            or anchor in query.metric.replace("_", " ")
            or anchor in {"recorded", "logged", "tracked", "\u8bb0\u5f55", "\u8bb0\u5f55\u7684"}
        ):
            return "other", query.language, []
        for phrase in (query.workout_text, query.metric_text, query.date_text):
            if not phrase.strip() or phrase.casefold() not in question.casefold():
                raise ValueError("Ungrounded workout or metric excerpt")
        if not quoted_window(query.date_text):
            return "other", query.language, []
        if query.activity not in REGIONS.keys() | MUSCLE_NAMES.keys() or (
            query.later_bedtime_text and query.metric != "sleep_duration"
        ):
            raise ValueError("Invalid workout metric selection")
        if query.later_bedtime_text.casefold() not in question.casefold():
            raise ValueError("Ungrounded bedtime follow-up")
        return query
    if call.name == "read_journal_day":
        read = JournalDay.model_validate_json(call.arguments_json)
        # Like a workout read without an anchor: with no quoted date this is not a request for
        # one day's entries, so the question stays on the normal read-only Q&A route.
        if not read.date_text.strip():
            return "other", read.language, []
        if (
            read.date_text.casefold() not in question.casefold()
            or read.followup_text not in question
            or read.day > clock.today
        ):
            raise ValueError("Invalid journal day")
        if read.followup_period == "independent" and re.search(
            r"\b(?:that day|ese d[ií]a|quel giorno|ce jour[- ]là)\b|\u90a3\u5929|\u5f53\u5929",
            read.followup_text,
            re.I,
        ):
            read.followup_period = "day"
        return read
    if call.name != "classify_journal_turn":
        raise ValueError("Invalid intake function")
    decision = JournalDecision.model_validate_json(call.arguments_json)
    if bool(decision.events) != (decision.intent in {"log", "correct"}):
        raise ValueError("Inconsistent journal decision")
    if decision.intent == "correct" and (
        len(decision.events) != 1
        or decision.events[0].kind != "workout"
        or decision.events[0].activity == "unknown"
    ):
        raise ValueError("A correction names one catalogued exercise")
    entries = []
    for index, event in enumerate(decision.events):
        if (
            any(part not in question for part in (event.note, event.duration_text))
            or event.date_text.casefold() not in question.casefold()
            or event.day > clock.today
            or (not event.date_text and event.day != clock.today)
            or (event.kind == "meal" and event.duration_text)
        ):
            raise ValueError("Ungrounded journal fields")
        entries.append(
            Entry(
                id=uuid5(message_id, str(index)),
                day=event.day,
                kind=event.kind,
                activity=event.activity,
                note=event.note,
                duration_text=event.duration_text or None,
            )
        )
    return decision.intent, decision.language, entries


def offline_workout_metric(question):
    # Offline mode only interprets explicit calendar and catalog phrases.
    if not re.search(r"[?？]|^\u770b\u770b|^\u67e5\u770b|^check|^compare", question, re.I):
        return None
    names = [(alias, activity) for activity, aliases in EXERCISES.items() for alias in aliases]
    # "Three days in a row" describes a streak, not a rowing exercise.
    exercise_text = re.sub(r"\bin a row\b", "", question, flags=re.I)
    exercise = next(
        (
            (alias, activity)
            for alias, activity in sorted(names, key=lambda x: -len(x[0]))
            if re.search(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])", exercise_text, re.I)
        ),
        None,
    )
    if not exercise:
        return None
    for language, period, sleep, later in (
        ("en", "last week", "sleep|slept", "later"),
        (
            "zh",
            "\u4e0a\u5468",
            "\u7761\u7720|\u7761\u4e86|\u7761\u5f97",
            "\u665a\u7761|\u7761\u5f97\u665a",
        ),
        ("es", "semana pasada", "dormí|sueño", "tarde"),
        ("fr", "semaine dernière", "dormi|sommeil", "tard"),
        ("it", "settimana scorsa", "dormito|sonno", "tardi"),
    ):
        if period not in question.casefold():
            continue
        patterns = {
            "sleep_duration": sleep,
            **{k: v for k, v in METRIC_ALIASES.items() if k != "sleep_duration"},
        }
        matches = [
            (k, m[0])
            for k, v in patterns.items()
            if (m := re.search(r"(?<![a-z])(?:" + v + r")(?![a-z])", question, re.I))
        ]
        if not matches:
            continue
        metric, phrase = max(matches, key=lambda item: len(item[1]))
        followup = re.search(later, question, re.I) if metric == "sleep_duration" else None
        return WorkoutMetricQuery(
            language=language,
            date_text=period,
            workout_text=exercise[0],
            activity=exercise[1],
            metric_text=phrase,
            metric=metric,
            day_offset=int(
                bool(
                    re.search(
                        "next day|day after|\u6b21\u65e5|\u7b2c\u4e8c\u5929|"
                        "día siguiente|lendemain|giorno dopo",
                        question,
                        re.I,
                    )
                )
            ),
            later_bedtime_text=followup[0] if followup else "",
        )
    return None


async def handle_journal(assistant, body, clock, owner, request, records_owner):
    async def read_metric(query):
        from healthops.assistant.orchestrator import CHANNEL_WORDS

        window = resolve_window(quoted_window(query.date_text), [body.question], clock, 93)
        if (
            not window
            or window.end_date > clock.today
            or (not body.provider and CHANNEL_WORDS.search(body.question))
        ):
            return None

        def read():
            with request.app.state.session_factory() as session:
                return analyze_workout_metric(
                    session,
                    owner,
                    records_owner,
                    body,
                    window,
                    query,
                )

        try:
            return await asyncio.to_thread(read)
        except ToolInputError as exc:
            raise HTTPException(422, str(exc)) from exc

    if assistant is None or not assistant.settings.structured_routing:
        query = offline_workout_metric(body.question)
        if query:
            return await read_metric(query)
        return await asyncio.to_thread(journal_turn, body, clock, owner, request)
    journal_body = body.model_copy(update={"message_id": body.message_id or uuid4()})
    try:
        async with (
            asyncio.timeout(assistant.settings.deadline_seconds),
            assistant._gate,
        ):
            decision = await classify(
                assistant.model, body.question, clock, journal_body.message_id
            )
    except (ModelError, TimeoutError) as exc:
        raise HTTPException(503, "Journal intent could not be verified. No entry saved.") from exc
    if isinstance(decision, WorkoutMetricQuery):
        return await read_metric(decision)
    if isinstance(decision, JournalDay):

        def read_rows():
            with request.app.state.session_factory() as session:
                rows = query_journal(decision.day, owner, session)
                return [r for r in rows if decision.kind == "all" or r["kind"] == decision.kind]

        rows = await asyncio.to_thread(read_rows)
        answer = journal_answer(rows, decision.language, decision.day)
        if decision.followup_text:
            question = decision.followup_text
            if decision.followup_period == "day":
                question += f" ({decision.day})"
            elif decision.followup_period == "week_comparison":
                monday = decision.day - timedelta(days=decision.day.weekday())
                end = min(clock.today, monday + timedelta(days=6))
                question += (
                    f" ({monday} to {end} versus "
                    f"{monday - timedelta(days=7)} to {monday - timedelta(days=1)})"
                )
            return JournalWithFollowup(
                rows,
                answer,
                question,
                decision.definition_topic,
                decision.day if decision.followup_period == "day" else None,
            )
        return rows, answer, None

    intent, language, entries = decision
    if intent == "clarify":
        prompts = {
            "en": "Which completed activity or meal should I log, and for which date?",
            "zh": (
                "\u8bf7\u544a\u8bc9\u6211\u8981\u8bb0\u5f55\u54ea\u4e00\u5929\u7684"
                "\u54ea\u9879\u8fd0\u52a8\u6216\u54ea\u987f\u996d。"
            ),
            "es": "¿Qué actividad o comida quieres registrar y de qué fecha?",
            "it": "Quale attività o pasto vuoi registrare e per quale data?",
            "fr": "Quelle activité ou quel repas souhaitez-vous noter, et à quelle date ?",
        }
        return [], prompts[language], None
    return await asyncio.to_thread(
        journal_turn,
        journal_body,
        clock,
        owner,
        request,
        classified=True,
        report=(language, entries) if intent == "log" else None,
        edit=(intent, language, entries[0] if entries else None)
        if intent in {"undo", "correct"}
        else None,
    )
