"""Explicitly saved, user-scoped self reports."""

import re
from datetime import date
from typing import Literal
from uuid import UUID, uuid4, uuid5

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text

from healthops.assistant.time_semantics import resolve
from healthops.auth import SessionDep, UserDep, visitor_owner
from healthops.tools.local_days import ToolInputError

router = APIRouter(prefix="/v1/journal")
REGIONS = {
    "general_workout": [],
    "mixed_workout": [],
    "chest_training": ["chest"],
    "shoulder_training": ["shoulders"],
    "pullup": ["lats", "biceps"],
    "lunge": ["quads", "glutes"],
    "lateral_raise": ["shoulders"],
    "core_training": ["core"],
    "bench_press": ["chest", "triceps", "shoulders"],
    "squat": ["quads", "glutes"],
    "pushup": ["chest", "triceps"],
    "row": ["back", "biceps"],
    "plank": ["core"],
    "calf_raise": ["gastrocnemius", "soleus"],
    "seated_calf_raise": ["soleus", "gastrocnemius"],
    "leg_training": ["legs"],
    "back_training": ["whole_back"],
    "lat_pulldown": ["lats"],
    "leg_curl": ["hamstrings"],
    "shoulder_press": ["shoulders", "triceps"],
    "shrug": ["traps"],
    "deadlift": ["glutes", "hamstrings", "back"],
    "curl": ["biceps"],
    "unknown": [],
}


BROAD_REGIONS = {
    "legs": ("quads", "glutes", "hamstrings", "gastrocnemius", "soleus"),
    "whole_back": ("lats", "traps", "lower_back"),
}
LEG_REGIONS = {"legs", *BROAD_REGIONS["legs"]}
MUSCLE_NAMES = {
    "hamstrings": (
        r"hamstrings?|biceps femoris|bíceps femoral|biceps fémoral|bicipite femorale|"
        r"ischio.jambiers|isquiotibiales|\u80a1\u4e8c\u5934\u808c|\u8158\u7ef3\u808c"
    ),
    "quads": r"quads?|quadriceps|cuádriceps|quadricipiti|quadricipite|\u80a1\u56db\u5934\u808c",
    "glutes": (
        r"glutes?|gluteus maximus|glúteos?|glutei|gluteo|fessiers?|"
        r"\u81c0\u5927\u808c|\u81c0\u808c"
    ),
    "gastrocnemius": r"gastrocnemius|gastrocnemio|gastrocnémien|\u8153\u80a0\u808c",
    "soleus": r"soleus|sóleo|soleo|soléaire|\u6bd4\u76ee\u9c7c\u808c",
    "core": r"abdominals?|abs|abdominales|addominali|abdominaux|\u8179\u808c",
    "chest": r"pecs?|pectorals?|\u80f8\u808c|\u80f8\u5927\u808c",
    "triceps": r"triceps|\u80b1\u4e09\u5934\u808c",
    "biceps": r"biceps(?! (?:femoris|fémoral))|\u80b1\u4e8c\u5934\u808c",
    "lower_back": r"lower back|erector spinae|\u7ad6\u810a\u808c|\u4e0b\u80cc",
    "lats": r"lats|latissimus dorsi|\u80cc\u9614\u808c",
    "shoulders": r"delts?|deltoids?|\u4e09\u89d2\u808c",
    "traps": r"traps|trapezius|\u659c\u65b9\u808c",
}


def _named_muscles(note):
    # Match standalone Latin names and adjacent CJK names in the saved source excerpt.
    named = []
    excluded = set()
    for region, aliases in MUSCLE_NAMES.items():
        pattern = r"(?<![a-z])(?:" + aliases + r")(?![a-z])"
        for match in re.finditer(pattern, note, re.I):
            if _negated(note[: match.start()]):
                excluded.add(region)
                continue
            named.append(region)
            break
    return named, excluded


class EntryFields(BaseModel, extra="forbid"):
    day: date
    kind: Literal["meal", "workout"]
    note: str = Field(min_length=1, max_length=2000)
    activity: str = "unknown"
    duration_text: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def check_activity(self):
        if (
            not self.note.strip()
            or self.activity not in REGIONS
            or (self.kind == "meal" and self.activity != "unknown")
        ):
            raise ValueError("Check the entry and exercise selection")
        return self


class Entry(EntryFields, extra="ignore"):
    id: UUID

    @model_validator(mode="after")
    def normalize_workout(self):
        # Run on both writes and reads so previously mismatched rows also display correctly.
        if self.kind == "workout":
            self.activity = resolve_exercise(self.note, self.activity)
        return self


def check_journal_day(day: date, timezone: str):
    try:
        today = resolve(timezone, None).today
    except ToolInputError as exc:
        raise HTTPException(422, str(exc)) from exc
    if day > today:
        raise HTTPException(422, "Journal entries must be dated today or earlier.")


def check_write_mode(request: Request):
    mode = request.app.state.settings.data_mode
    declared = request.headers.get("X-HealthOps-Data-Kind")
    if (mode != "development" and declared != mode) or (
        declared == "personal" and mode != "personal"
    ):
        raise HTTPException(403, "Journal data kind does not match this environment.")


@router.post("/events")
def save(entry: Entry, user: UserDep, session: SessionDep, request: Request, timezone: str = "UTC"):
    check_journal_day(entry.day, timezone)
    check_write_mode(request)
    save_journal_events([entry], visitor_owner(request, session, user), session)
    return entry


@router.put("/events/{entry_id}", response_model=Entry)
def edit_event(
    entry_id: UUID,
    entry: EntryFields,
    user: UserDep,
    session: SessionDep,
    request: Request,
    timezone: str = "UTC",
):
    check_write_mode(request)
    check_journal_day(entry.day, timezone)
    key = {"uid": visitor_owner(request, session, user), "id": entry_id}
    saved = session.execute(
        text("SELECT kind, activity FROM journal_events WHERE user_id=:uid AND id=:id FOR UPDATE"),
        key,
    ).one_or_none()
    if saved is None:
        raise HTTPException(404, "Journal entry not found.")
    if saved.kind != entry.kind:
        raise HTTPException(409, "The kind of a saved journal entry cannot be changed.")
    updated = Entry(id=entry_id, **entry.model_dump())
    # Older clients submit the previous dropdown value when replacing the note.
    # If the user actually picked a conflicting new activity, let them resolve it.
    if entry.activity not in {"unknown", saved.activity, updated.activity}:
        raise HTTPException(
            422,
            "The note describes a different workout. Update the note or select Detect from note.",
        )
    values = updated.model_dump(exclude={"id"})
    session.execute(
        text(
            "UPDATE journal_events SET day=:day, note=:note, activity=:activity, "
            "duration_text=:duration_text WHERE user_id=:uid AND id=:id"
        ),
        key | values,
    )
    session.commit()
    return updated


@router.delete("/events/{entry_id}")
def delete_event(entry_id: UUID, user: UserDep, session: SessionDep, request: Request):
    check_write_mode(request)
    result = session.execute(
        text("DELETE FROM journal_events WHERE user_id=:uid AND id=:id"),
        {"uid": visitor_owner(request, session, user), "id": entry_id},
    )
    if not result.rowcount:
        raise HTTPException(404, "Journal entry not found.")
    session.commit()
    return {"id": entry_id, "deleted": 1}


def save_journal_events(entries, user_id, session):
    for entry in entries:
        insert_event(entry, user_id, session)
    session.commit()


def insert_event(entry, user_id, session):
    params = entry.model_dump() | {"user_id": user_id}
    session.execute(
        text(
            "INSERT INTO journal_events (user_id,id,day,kind,note,activity,duration_text) VALUES "
            "(:user_id,:id,:day,:kind,:note,:activity,:duration_text) ON CONFLICT DO NOTHING"
        ),
        params,
    )
    saved = (
        session.execute(
            text(
                "SELECT id,day,kind,note,activity,duration_text FROM journal_events "
                "WHERE user_id=:user_id AND id=:id"
            ),
            params,
        )
        .mappings()
        .one()
    )
    if Entry.model_validate(saved) != entry:
        raise HTTPException(409, "Entry identifier already used")


@router.get("/events")
def events(day: date, user: UserDep, session: SessionDep, request: Request):
    rows = query_journal(day, visitor_owner(request, session, user), session)
    return body_map_rows(rows)


def body_map_rows(rows):
    """Project one visitor's day onto the SVG without changing journal evidence."""
    # The original "back" region of rows/deadlifts is the paired lat path.
    specific = {
        "lats" if r == "back" else r
        for row in rows
        for r in row["regions"]
        if r not in BROAD_REGIONS
    }
    result = []
    for row in rows:
        display = []
        for region in row["regions"]:
            if region in BROAD_REGIONS:
                members = BROAD_REGIONS[region]
                if specific.isdisjoint(members):
                    display.extend(members)
            else:
                display.append("lats" if region == "back" else region)
        if display != row["regions"]:
            row = row | {"display_regions": display}
        result.append(row)
    return result


def query_journal(day, user_id, session, end=None):
    rows = session.execute(
        text(
            "SELECT id,day,kind,note,activity,duration_text FROM journal_events "
            "WHERE user_id=:uid AND day BETWEEN :day AND :end ORDER BY day,id"
        ),
        {"uid": user_id, "day": day, "end": end or day},
    ).mappings()
    result = []
    for row in rows:
        entry = Entry.model_validate(row)
        regions = (
            ["digestive"] if entry.kind == "meal" else workout_regions(entry.activity, entry.note)
        )
        result.append(entry.model_dump(exclude_none=True) | {"regions": regions})
    return result


def journal_question(question):
    """Match a complete, date-scoped journal request in a supported language."""
    import re

    prompts = {
        "en": "Show my journal for",
        "es": "Muestra mi diario del",
        "fr": "Affiche mon journal du",
        "it": "Mostra il mio diario del",
        "zh": "\u67e5\u770b\u6211\u7684\u65e5\u5fd7",
    }
    for language, prefix in prompts.items():
        match = re.fullmatch(
            re.escape(prefix) + r"\s*(\d{4}-\d{2}-\d{2})[.?!]?", question.strip(), re.I
        )
        if match:
            try:
                return language, date.fromisoformat(match[1])
            except ValueError:
                return None
    return None


def daily_question(question, clock):
    # Structured date phrases keep journal reads independent of device metrics.
    patterns = {
        "en": (
            r"what (?:did i eat|meals did i log)",
            r"what (?:workouts did i (?:do|log)|exercises did i do)",
        ),
        "es": (r"qué comí", r"qué ejercicios hice"),
        "it": (r"cosa ho mangiato", r"quali esercizi ho fatto"),
        "fr": (r"qu.ai-je mangé", r"quels exercices ai-je faits"),
    }
    q = question.strip(" ¿?？.!。").casefold()
    for lang, (meal, workout) in patterns.items():
        dates = VOCAB[lang][0]
        for kind, pattern in (("meal", meal), ("workout", workout)):
            match = re.fullmatch(rf"(?:{pattern}) ({dates})", q)
            if match:
                day = clock.yesterday if match[1] == dates.split("|")[0] else clock.today
                return lang, day, kind
    match = re.fullmatch(
        r"(?:\u6211)?(\u4eca\u5929|\u6628\u5929)(?:\u6211)?(\u5403|\u7ec3|\u505a)\u4e86(?:\u4ec0\u4e48|\u54ea\u4e9b)(?:\u8fd0\u52a8|\u8bad\u7ec3|\u52a8\u4f5c|\u98df\u7269)?",
        q,
    )
    if match:
        return (
            "zh",
            clock.yesterday if match[1] == "\u6628\u5929" else clock.today,
            "meal" if match[2] == "\u5403" else "workout",
        )
    return None


def display_note(row):
    duration = row.get("duration_text")
    return (
        f"{row['note']} · {duration}" if duration and duration not in row["note"] else row["note"]
    )


def journal_answer(rows, language, day):
    labels = {
        "en": "Journal entries",
        "es": "Entradas del diario",
        "it": "Voci del diario",
        "fr": "Entrées du journal",
        "zh": "\u65e5\u5fd7\u8bb0\u5f55",
    }
    title = labels[language]
    return f"{day} · {title} ({len(rows)})" + "".join(f"\n• {display_note(r)}" for r in rows)


@router.get("/days")
def recorded_days(start: date, end: date, user: UserDep, session: SessionDep, request: Request):
    if not 0 <= (end - start).days <= 62:
        raise HTTPException(422, "Choose a calendar window of up to 63 days.")
    return session.scalars(
        text(
            "SELECT DISTINCT day FROM journal_events WHERE user_id=:uid "
            "AND day BETWEEN :start AND :end ORDER BY day"
        ),
        {"uid": visitor_owner(request, session, user), "start": start, "end": end},
    ).all()


# Explicit self reports only. Each language supplies a completed-action grammar.
# Only known activities are eligible for automatic workout writes.
VOCAB = {
    "en": (
        "yesterday|today",
        "i (?:did|performed|trained|finished|completed)",
        "i (?:ate|had for dinner)",
        "last week",
        "leg",
    ),
    "zh": (
        "\u6628\u5929|\u4eca\u5929",
        "(?:\u6211)?(?:\u505a\u4e86|\u7ec3\u4e86|\u5b8c\u6210\u4e86)",
        "(?:\u6211)?(?:\u665a\u996d|\u65e9\u9910|\u5348\u996d|\u665a\u9910)?\u5403\u4e86",
        "\u4e0a\u5468",
        "\u817f",
    ),
    "it": ("ieri|oggi", "ho fatto", "ho mangiato", "la settimana scorsa", "gamb"),
    "fr": (
        "hier|aujourd’hui|aujourd'hui",
        "j['’]ai fait",
        "j['’]ai mangé",
        "la semaine dernière",
        "jambe",
    ),
    "es": ("ayer|hoy", "hice", "comí", "la semana pasada", "pierna"),
}


def _forms(*names):
    """English movement names in the singular and plural, also used by offline queries."""
    return tuple(
        form for name in names for form in (name, name + ("es" if name.endswith("press") else "s"))
    )


EXERCISES = {
    "chest_training": (
        "upper chest",
        "chest day",
        "chest training",
        "chest workout",
        "trained chest",
        "\u7ec3\u80f8",
        "\u80f8\u90e8\u8bad\u7ec3",
    ),
    "shoulder_training": (
        "shoulder day",
        "shoulder training",
        "shoulder workout",
        "trained shoulders",
        "trained shoulder",
        "\u7ec3\u80a9",
        "\u80a9\u90e8\u8bad\u7ec3",
    ),
    "pullup": (
        *_forms("pull-up", "pull up", "pullup", "chin-up", "chin up", "chinup"),
        "\u5f15\u4f53\u5411\u4e0a",
    ),
    "lunge": (*_forms("lunge"), "\u5f13\u6b65"),
    "lateral_raise": (*_forms("lateral raise"), "\u4fa7\u5e73\u4e3e"),
    "core_training": (
        "\u8179\u808c",
        "\u6838\u5fc3\u8bad\u7ec3",
        "ab workout",
        "abdominal workout",
        "core workout",
        "core training",
    ),
    "bench_press": (
        "\u5367\u63a8",
        *_forms("bench press"),
        "press de banca",
        "panca piana",
        "développé couché",
    ),
    "general_workout": ("\u5065\u8eab",),
    "seated_calf_raise": (
        "\u5750\u59ff\u63d0\u8e35",
        *_forms("seated calf raise"),
        "elevaciones de talones sentado",
        "calf raise da seduto",
        "mollets assis",
    ),
    "calf_raise": (
        "\u63d0\u8e35",
        *_forms("calf raise"),
        "elevaciones de talones",
        "extensions des mollets",
    ),
    "squat": ("\u6df1\u8e72", *_forms("squat"), "sentadilla", "sentadillas", "accosciata"),
    "pushup": (
        "\u4fef\u5367\u6491",
        *_forms("push-up", "push up", "pushup"),
        "flexiones",
        "piegamenti",
        "pompes",
    ),
    "row": ("\u5212\u8239", "row", "rows", "rematore", "remo", "rowing"),
    "plank": ("\u5e73\u677f\u652f\u6491", *_forms("plank"), "plancha", "gainage"),
    "leg_curl": ("\u817f\u5f2f\u4e3e", *_forms("leg curl"), "curl femoral", "curl des jambes"),
    "shoulder_press": (
        "\u80a9\u63a8",
        "\u63a8\u80a9",
        *_forms("shoulder press", "overhead press", "military press"),
        "press de hombro",
        "développé épaules",
    ),
    "deadlift": (
        "\u786c\u62c9",
        *_forms("deadlift"),
        "peso muerto",
        "stacco da terra",
        "soulevé de terre",
    ),
    "shrug": ("\u8038\u80a9", *_forms("shrug"), "haussement d’épaules"),
    "curl": ("\u5f2f\u4e3e", *_forms("curl")),
    "lat_pulldown": (
        *_forms("lat pulldown", "lat pull-down", "lat pull down"),
        "\u9ad8\u4f4d\u4e0b\u62c9",
        "jalón al pecho",
        "lat machine",
        "tirage vertical",
    ),
    "back_training": (
        "back day",
        "back workout",
        "back training",
        "trained back",
        "\u7ec3\u80cc",
        "\u80cc\u90e8\u8bad\u7ec3",
        "entraînement du dos",
        "allenamento schiena",
        "entrenamiento de espalda",
    ),
    "leg_training": (
        "\u817f\u90e8\u8bad\u7ec3",
        "\u817f",
        "leg day",
        "leg training",
        "leg workout",
        "trained legs",
        "legs",
        "piernas",
        "gambe",
        "jambes",
    ),
}


def _phrase(text):
    return re.sub(r"[\s\u2010-\u2015-]+", " ", text.casefold()).strip()


# Longest match first, so a seated calf raise is not also a standing calf raise.
_ALIASES = {_phrase(alias): name for name, aliases in EXERCISES.items() for alias in aliases}


def _catalog_pattern(broad):
    names = [
        alias
        for alias, name in _ALIASES.items()
        if name.endswith(("_training", "_workout")) == broad
    ]
    return re.compile(
        r"(?<![a-z])(?:"
        + "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
        + r")(?![a-z])"
    )


_MOVEMENTS = _catalog_pattern(broad=False)
_SESSIONS = _catalog_pattern(broad=True)
# Only interpret a bare "back" as a workout in a label or an explicit training phrase.
_AREAS = {
    "chest": "chest_training",
    "shoulder": "shoulder_training",
    "shoulders": "shoulder_training",
    "back": "back_training",
    "leg": "leg_training",
    "legs": "leg_training",
    "core": "core_training",
    "\u80cc": "back_training",
    "\u80f8": "chest_training",
    "\u80a9": "shoulder_training",
    "\u80a9\u8180": "shoulder_training",
}


def _negated(prefix):
    return re.search(
        r"(?:\b(?:no|not|never|didn['’]t|except|without|skipped|sans|sin|senza)\s+"
        r"(?:(?:do|train|work|my|any)\s+)*|\u6ca1\u7ec3|\u6ca1\u505a|\u4e0d\u7ec3|\u9664\u4e86)$",
        prefix,
        re.I,
    )


def workout_activities(note):
    # Prefer a precise movement to a body area in the same clause ("back squats",
    # "trained shoulder press"). Separate clauses can describe several movements.
    phrase = re.sub(r"\bin a row\b", "", _phrase(note))
    found = []
    for part in re.split(r"\s*(?:[,;/&+]|、|\band\b)\s*", phrase):
        part = part.strip(".! ")
        for pattern in (_MOVEMENTS, _SESSIONS):
            matches = [
                _ALIASES[m[0]] for m in pattern.finditer(part) if not _negated(part[: m.start()])
            ]
            if matches:
                found.extend(matches)
                break
        else:
            area = re.sub(r"^(?:\u6211)?\u7ec3\u4e86", "", part)
            trained = re.search(
                r"\b(?:trained|train|training|worked(?: on)?|did) (?:my )?([a-z]+)\b", part
            )
            if trained and not _negated(part[: trained.start()]):
                area = trained[1]
            if area in _AREAS:
                found.append(_AREAS[area])
    return list(dict.fromkeys(found))


def _workout(note, fallback):
    """Use the same evidence for the persisted activity, workout queries and the SVG."""
    matches = workout_activities(note)
    named, excluded = _named_muscles(note)
    if not matches and named and not set(named).intersection(REGIONS[fallback]):
        fallback = "general_workout"
        for activity, areas in (
            ("leg_training", LEG_REGIONS),
            ("back_training", BROAD_REGIONS["whole_back"]),
            ("chest_training", ("chest",)),
            ("shoulder_training", ("shoulders",)),
            ("core_training", ("core",)),
        ):
            if set(named).issubset(areas):
                fallback = activity
                break
    activity = matches[0] if matches else fallback
    if len(matches) > 1:
        activity = "mixed_workout"
    regions = list(dict.fromkeys(r for name in matches or [activity] for r in REGIONS[name]))
    # A named muscle refines a broad session. Keep unrelated movements on the same line.
    if named:
        if not matches:
            return activity, named
        regions = [r for r in regions if set(BROAD_REGIONS.get(r, (r,))).isdisjoint(named)] + named
    display = []
    for region in regions:
        members = BROAD_REGIONS.get(region, ())
        if excluded.intersection(members):
            display.extend(r for r in members if r not in excluded)
        elif region not in excluded:
            display.append(region)
    return activity, display


def resolve_exercise(description, fallback="unknown"):
    return _workout(description, fallback)[0]


def workout_regions(activity, note):
    return _workout(note, activity)[1]


def parse_report(question, clock, message_id):
    if not message_id or re.search(
        r"[?？]|(?:\u6ca1|\u6ca1\u6709|\u6253\u7b97|\u8ba1\u5212|\u5982\u679c|\u660e\u5929|\u540e\u5929)|\b(?:not|never|if|tomorrow|demain|mañana|domani)\b",
        question,
        re.I,
    ):
        return None
    for lang, (dates, workout, meal, _, _) in VOCAB.items():
        normalized = re.sub(
            rf"^({dates}|\d{{4}}-\d{{2}}-\d{{2}})[,，]\s*", r"\1 ", question.strip(), flags=re.I
        )
        if lang == "zh":
            # Normalize completed predicate forms while keeping the reported subject and date.
            normalized = re.sub(
                r"(?<!\u4e0d)(\u5065\u8eab|\u7ec3\u817f|\u7ec3\u80cc)\u4e86(?=[。！!，,]|$)",
                lambda m: "\u505a\u4e86" + m[1],
                normalized,
            )
            # A leading additive follows the subject/date in a new journal turn.
            # Only an additive between completed predicates starts another entry.
            normalized = re.sub(
                rf"^((?:\u6211)?(?:(?:{dates}|\d{{4}}-\d{{2}}-\d{{2}})[,， ]*)?(?:\u6211)?)"
                r"(?:\u8fd8|\u4e5f|\u53c8)(?=\u5403\u4e86|\u505a\u4e86|\u7ec3\u4e86)",
                r"\1",
                normalized,
            )
            normalized = re.sub(
                r"[,，]?\s*(?:\u53c8|\u8fd8|\u4e5f)(?=\u5403\u4e86|\u505a\u4e86|\u7ec3\u4e86)",
                "，",
                normalized,
            )
            if re.search(
                r"\u5417|\u662f\u5426|\u600e\u4e48|\u4e3a\u4ec0\u4e48|\u51e0\u6b21|\u591a\u5c11|\u662f\u4e0d\u662f|\u8981\u4e0d\u8981|\u60f3\u77e5\u9053",
                normalized,
            ):
                continue
        pieces = re.split(
            r"(?:[,，;；。、]\s*|\s+(?:and|et|e|y)\s+|\u7136\u540e|\u5e76\u4e14)"
            r"(?=(?:\u6211|\u665a\u996d|\u65e9\u9910|\u5348\u996d"
            r"|\u5403\u4e86|\u505a\u4e86|\u7ec3\u4e86|i |ate |did |ho |j['’]|hice |comí ))",
            normalized,
            flags=re.I,
        )
        if len(pieces) > 32:
            return None
        entries = []
        day = clock.today
        for index, piece in enumerate(pieces):
            if index and lang == "en" and piece.lower().startswith(("ate ", "did ")):
                piece = "I " + piece
            match = re.fullmatch(
                rf"(?:\u6211)?(?:(?P<day>{dates}|\d{{4}}-\d{{2}}-\d{{2}})\s*[,，]?\s*)?"
                rf"(?:(?P<exercise>{workout})|{meal})\s*(?P<note>.+?)[.!。！]?",
                piece,
                re.I,
            )
            if not match:
                break
            note = match["note"].strip()
            trailing = re.search(rf"\s+(?:on )?({dates}|\d{{4}}-\d{{2}}-\d{{2}})$", note, re.I)
            phrase = match["day"] or (trailing[1] if trailing else None)
            if trailing:
                note = note[: trailing.start()].strip()
            if phrase:
                if phrase[0].isdigit():
                    try:
                        day = date.fromisoformat(phrase)
                    except ValueError:
                        raise HTTPException(422, "Invalid journal date")
                else:
                    day = clock.yesterday if phrase.lower() == dates.split("|")[0] else clock.today
            if day > clock.today:
                raise HTTPException(422, "Journal entries must be dated today or earlier")
            activity = resolve_exercise(note) if match["exercise"] else "unknown"
            # Avoid treating unrelated completed actions as training.
            if match["exercise"] and activity == "unknown" and not workout_regions(activity, note):
                break
            if re.search(r"\d{4}-\d{2}-\d{2}", note):
                break
            if not note:
                break
            entries.append(
                Entry(
                    id=uuid5(message_id, str(index)),
                    day=day,
                    kind="workout" if match["exercise"] else "meal",
                    note=note,
                    activity=activity,
                )
            )
        else:
            return lang, entries
    return None


def weekly_legs(question):
    q = question.casefold()
    for lang, (_, _, _, week, leg) in VOCAB.items():
        if (
            week in q
            and leg in q
            and any(
                w in q
                for w in (
                    "\u51e0\u5929",
                    "\u591a\u5c11\u5929",
                    "how many days",
                    "cuántos días",
                    "quanti giorni",
                    "combien de jours",
                )
            )
        ):
            return lang
    return None


UNDO_LABELS = {
    "en": "Entry removed",
    "zh": "\u5df2\u64a4\u9500\u8bb0\u5f55",
    "it": "Registrazione annullata",
    "es": "Registro eliminado",
    "fr": "Saisie annulée",
}
# Without a model (offline backend) only these fixed commands undo the receipt. On the Vertex
# path the journal intake model classifies undo and correction requests in any wording.
UNDO_COMMANDS = {
    "undo my last entry": "en",
    "\u64a4\u9500\u521a\u624d\u7684\u8bb0\u5f55": "zh",
    "annulla l’ultima registrazione": "it",
    "deshacer el último registro": "es",
    "annuler la dernière saisie": "fr",
}


def undo_report(receipt, user_id, session):
    # Receipt IDs are scoped to the authenticated owner just like reads and inserts.
    ids = [uuid5(receipt, str(i)) for i in range(32)]
    result = session.execute(
        text("DELETE FROM journal_events WHERE user_id=:uid AND id = ANY(:ids)"),
        {"uid": user_id, "ids": ids},
    )
    session.commit()
    return result.rowcount


def journal_turn(body, clock, user_id, request, *, classified=False, report=None, edit=None):
    """Read or write the journal for one turn.

    ``classified`` turns come from the intake model: ``report`` holds proposed entries and
    ``edit`` is ``("undo", language, None)`` or ``("correct", language, entry)``. Offline turns
    are parsed here with fixed patterns.
    """
    target = journal_question(body.question)
    daily = daily_question(body.question, clock)
    message_id = body.message_id or uuid4()
    undo = correction = None
    if classified:
        kind, language, entry = edit or (None, None, None)
        if body.journal_receipt and kind == "undo":
            undo = UNDO_LABELS[language]
        if body.journal_receipt and kind == "correct":
            correction = entry.note, entry.activity
    else:
        report = parse_report(body.question, clock, message_id)
        if body.journal_receipt:
            language = UNDO_COMMANDS.get(body.question.casefold().strip(".!。！"))
            undo = UNDO_LABELS[language] if language else None
            correction = corrected_exercise(body.question)
    week = weekly_legs(body.question)
    if body.conversation_id and not report:
        return None
    if not (target or daily or report or week or undo or correction):
        return None
    with request.app.state.session_factory() as session:
        if report or undo or correction:
            mode = request.app.state.settings.data_mode
            if mode != "development" and request.headers.get("X-HealthOps-Data-Kind") != mode:
                raise HTTPException(403, "Journal writing is unavailable in this session.")
            if body.conversation_id:
                # Close the interrupted clarification in the same transaction as the inserts.
                from healthops.assistant.conversations import close_pending

                close_pending(session, body.conversation_id, user_id, body.conversation_version)
            if correction:
                description, activity = correction
                ids = [uuid5(body.journal_receipt, str(i)) for i in range(32)]
                candidates = session.scalars(
                    text(
                        "SELECT id FROM journal_events WHERE user_id=:uid "
                        "AND kind='workout' AND id=ANY(:ids) FOR UPDATE"
                    ),
                    {"uid": user_id, "ids": ids},
                ).all()
                if len(candidates) != 1:
                    raise HTTPException(409, "Choose a receipt with one workout to correct.")
                row = (
                    session.execute(
                        text(
                            "UPDATE journal_events SET note=:note, activity=:activity, "
                            "duration_text=NULL "
                            "WHERE user_id=:uid AND id=:id RETURNING id, day, note, activity, kind"
                        ),
                        {
                            "uid": user_id,
                            "id": candidates[0],
                            "note": description,
                            "activity": activity,
                        },
                    )
                    .mappings()
                    .one()
                )
                session.commit()
                return [dict(row)], f"{row['day']} · {description}", body.journal_receipt
            if undo:
                count = undo_report(body.journal_receipt, user_id, session)
                return [], f"{undo}: {count}", None
            lang, entries = report
            save_journal_events(entries, user_id, session)
            rows = [entry.model_dump() for entry in entries]
            receipt = {
                "zh": "\u5df2\u8bb0\u5f55",
                "en": "Saved",
                "es": "Registrado",
                "it": "Registrato",
                "fr": "Enregistré",
            }[lang]
            return (
                rows,
                receipt + "\n" + "\n".join(f"{r['day']} · {display_note(r)}" for r in rows),
                message_id,
            )
        if week:
            rows = [
                r
                for r in query_journal(clock.last_week_start, user_id, session, clock.last_week_end)
                if LEG_REGIONS.intersection(r["regions"])
            ]
            days = sorted({str(r["day"]) for r in rows})
            label = {
                "zh": "\u4e0a\u5468\u8bb0\u5f55\u817f\u90e8\u8bad\u7ec3\u7684\u5929\u6570",
                "en": "Leg training days last week",
                "es": "Días de piernas la semana pasada",
                "it": "Giorni di allenamento gambe la settimana scorsa",
                "fr": "Jours de musculation des jambes la semaine dernière",
            }[week]
            return rows, f"{label}: {len(days)}" + (" · " + ", ".join(days) if days else ""), None
        language, day = daily[:2] if daily else target
        rows = query_journal(day, user_id, session)
        if daily:
            rows = [row for row in rows if row["kind"] == daily[2]]
        return rows, journal_answer(rows, language, day), None


def corrected_exercise(question):
    """Offline backend only: fixed correction commands followed by a catalogued exercise."""
    match = re.fullmatch(
        r"(?:\u628a\u521a\u624d\u7684\u52a8\u4f5c\u6539\u6210"
        r"|\u521a\u624d\u5176\u5b9e\u662f|correct the last exercise to |"
        r"corrige el ejercicio a |corrige l’exercice en |correggi l’esercizio in )(.+?)[.!。！]?",
        question.strip(),
        re.I,
    )
    if match:
        activity = resolve_exercise(match[1])
        if activity != "unknown":
            return match[1], activity
    return None
