"""Read wearable measurements for dates selected from a visitor’s workout journal."""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from statistics import mean

from healthops.assistant.presentation import provider_name
from healthops.journal import BROAD_REGIONS, query_journal, workout_activities
from healthops.schemas import UNITS, Metric
from healthops.tools.daily_summary import summarize_days
from healthops.tools.local_days import LocalDayWindow
from healthops.tools.queries import fetch_metric_history


@dataclass
class WorkoutMetricReport:
    rows: list
    answer: str
    evidence: dict
    has_readings: bool


# Daily vendor totals support a date comparison only. Only a sleep interval
# can supply a recorded sleep start. Never mix the two representations.
LABELS = {
    "en": {
        "training_dates": "Logged leg days",
        "no_workouts": "No matching workouts",
        "usual": "Usual sleep (preceding 14 nights)",
        "interval": "sleep interval",
        "daily": "daily sleep total only",
        "missing": "no comparable sleep data",
        "start": "recorded sleep start",
        "usual_start": "usual start",
        "later": "later",
        "earlier": "same or earlier",
        "no_bedtime": "bedtime unavailable from daily totals",
        "no_baseline": "no baseline",
    },
    "es": {
        "training_dates": "Días de piernas",
        "no_workouts": "Sin entrenamientos coincidentes",
        "usual": "Sueño habitual (14 noches anteriores)",
        "interval": "intervalo de sueño",
        "daily": "solo total diario",
        "missing": "sin datos comparables",
        "start": "inicio del sueño registrado",
        "usual_start": "inicio habitual",
        "later": "más tarde",
        "earlier": "igual o antes",
        "no_bedtime": "el total diario no indica la hora de acostarse",
        "no_baseline": "sin referencia",
    },
    "it": {
        "training_dates": "Giorni di gambe",
        "no_workouts": "Nessun allenamento corrispondente",
        "usual": "Sonno abituale (14 notti precedenti)",
        "interval": "intervallo di sonno",
        "daily": "solo totale giornaliero",
        "missing": "dati non confrontabili",
        "start": "inizio del sonno registrato",
        "usual_start": "inizio abituale",
        "later": "più tardi",
        "earlier": "uguale o prima",
        "no_bedtime": "l'orario non è disponibile dal totale giornaliero",
        "no_baseline": "senza riferimento",
    },
    "fr": {
        "training_dates": "Jours de jambes",
        "no_workouts": "Aucun entraînement correspondant",
        "usual": "Sommeil habituel (14 nuits précédentes)",
        "interval": "intervalle de sommeil",
        "daily": "total quotidien uniquement",
        "missing": "aucun sommeil comparable",
        "start": "début du sommeil enregistré",
        "usual_start": "début habituel",
        "later": "plus tard",
        "earlier": "à la même heure ou avant",
        "no_bedtime": "le total quotidien ne donne pas l’heure du coucher",
        "no_baseline": "sans référence",
    },
    "zh": {
        "training_dates": "\u7ec3\u817f\u65e5\u671f",
        "no_workouts": "\u6ca1\u6709\u5339\u914d\u7684\u8bad\u7ec3\u8bb0\u5f55",
        "usual": "\u5e73\u65f6\u7761\u7720\uff08\u6b64\u524d14\u665a\uff09",
        "interval": "\u591c\u95f4\u7761\u7720\u533a\u95f4",
        "daily": "\u4ec5\u6709\u5f53\u65e5\u7761\u7720\u603b\u91cf",
        "missing": "\u7f3a\u5c11\u53ef\u6bd4\u8f83\u7684\u7761\u7720\u6570\u636e",
        "start": "\u8bb0\u5f55\u7684\u7761\u7720\u5f00\u59cb\u65f6\u95f4",
        "usual_start": "\u5e73\u65f6\u5f00\u59cb\u65f6\u95f4",
        "later": "\u8f83\u665a",
        "earlier": "\u76f8\u540c\u6216\u8f83\u65e9",
        "no_bedtime": "\u6bcf\u65e5\u603b\u91cf\u65e0\u6cd5\u786e\u5b9a\u5c31\u5bdd\u65f6\u95f4",
        "no_baseline": "\u7f3a\u5c11\u57fa\u7ebf",
    },
}


def sleep_series(history, window):
    """Index comparable observations by provider, representation and evening date."""
    series = defaultdict(dict)
    daily = summarize_days(
        history.records, Metric.SLEEP_DURATION, window, history.context_intervals
    )
    for source in daily.providers:
        for day in source.days:
            if day.daily_total is not None:
                series[source.provider, "daily"][day.date] = (float(day.daily_total), None)

    # Noon-to-noon assigns a post-midnight start to the preceding evening.
    # Exclude overlaps and intervals extending beyond that night's bounds.
    grouped = defaultdict(list)
    overlapping = set()
    previous = {}
    for row in sorted([*history.records, *history.context_intervals], key=lambda r: r.started_at):
        if row.aggregation != "interval_total" or row.ended_at <= row.started_at:
            continue
        start = row.started_at.astimezone(window.zone)
        evening = start.date() - timedelta(days=int(start.hour < 12))
        key = (row.provider, evening)
        prior = previous.get(row.provider)
        if prior and prior[0] > row.started_at:
            overlapping.update((key, prior[1]))
        if not prior or prior[0] <= row.ended_at:
            previous[row.provider] = (row.ended_at, key)
        end = row.ended_at.astimezone(window.zone)
        if 12 <= start.hour < 18 and end.date() == start.date() and end.hour < 18:
            continue  # An afternoon nap does not belong to the subsequent night.
        grouped[key].append(row)
    for (source, day), intervals in grouped.items():
        if (source, day) in overlapping:
            continue
        start = intervals[0].started_at.astimezone(window.zone)
        end = intervals[-1].ended_at.astimezone(window.zone)
        # Restrict to overnight sleep; a daytime nap alone cannot anchor a bedtime.
        if (
            start.hour in range(6, 18)
            or end.date() > day + timedelta(days=1)
            or (end.date() > day and end.hour >= 12)
        ):
            continue
        onset = (start.hour * 60 + start.minute - 720) % 1440
        series[source, "interval"][day] = (float(sum(row.value for row in intervals)), onset)
    return series


def clock_text(minutes_after_noon):
    minutes = (round(minutes_after_noon) + 720) % 1440
    return f"{minutes // 60:02}:{minutes % 60:02}"


def workout_rows(session, owner, window, activity, phrase):
    broad = {
        "leg_training": {"legs", *BROAD_REGIONS["legs"]},
        "back_training": {"whole_back", "back", *BROAD_REGIONS["whole_back"]},
        "chest_training": {"chest"},
        "shoulder_training": {"shoulders"},
    }
    # Unknown exercises use the quoted name, ignoring generic English cohort suffixes.
    name = re.sub(r"\s+(?:days?|sessions?|workouts?)$", "", phrase.casefold()).strip()
    rows = query_journal(window.start_date, owner, session, window.end_date)
    return [
        row
        for row in rows
        if row["kind"] == "workout"
        and (
            activity == "general_workout"
            or (activity != "unknown" and row["activity"] == activity)
            or (row["activity"] == "mixed_workout" and activity in workout_activities(row["note"]))
            or activity in row["regions"]
            or broad.get(activity, set()).intersection(row["regions"])
            or (activity == "unknown" and name and name in row["note"].casefold())
        )
    ]


def analyze_workout_metric(session, journal_owner, records_owner, body, window, query):
    labels = LABELS[query.language]
    start, end = window.start_date, window.end_date
    baseline = start - timedelta(days=14)
    rows = workout_rows(session, journal_owner, window, query.activity, query.workout_text)
    dates = sorted({row["day"] for row in rows})
    check_later = bool(query.later_bedtime_text)
    evidence = dict(
        metric=query.metric,
        day_offset=query.day_offset,
        start=str(start),
        end=str(end),
        timezone=body.timezone,
        baseline_start=str(baseline),
        baseline_end=str(start - timedelta(days=1)),
        training_dates=list(map(str, dates)),
        comparisons=[],
    )
    lines = [
        f"{query.workout_text} ({start} – {end}): "
        + (", ".join(map(str, dates)) or labels["no_workouts"])
    ]
    if dates and query.metric != "sleep_duration":
        bounds = LocalDayWindow.from_dates(
            body.timezone, baseline, end + timedelta(days=query.day_offset), 110
        )
        metrics = (
            [Metric.HRV_SDNN, Metric.HRV_RMSSD] if query.metric == "hrv" else [Metric(query.metric)]
        )
        for metric in metrics:
            history = fetch_metric_history(
                session, records_owner, metric, bounds, body.provider, include_overlap_context=True
            )
            summary = summarize_days(history.records, metric, bounds, history.context_intervals)
            for source in summary.providers:
                for kind in ("daily_total", "interval_total_sum", "sample_mean", "daily_summary"):
                    values = {
                        d.date: float(getattr(d, kind))
                        for d in source.days
                        if getattr(d, kind) is not None
                    }
                    usual = [v for d, v in values.items() if baseline <= d < start]
                    for training_day in dates:
                        day = training_day + timedelta(days=query.day_offset)
                        if day not in values:
                            continue
                        value = values[day]
                        point = dict(
                            day=str(day),
                            training_day=str(training_day),
                            metric=metric.value,
                            provider=source.provider,
                            kind=kind,
                            value=value,
                            unit=UNITS[metric],
                            baseline_n=len(usual),
                        )
                        label = (
                            metric.value.replace("_", " ")
                            .replace("hrv", "HRV")
                            .replace("rmssd", "RMSSD")
                            .replace("sdnn", "SDNN")
                        )
                        line = (
                            f"{day} · {provider_name(source.provider)} · {label} "
                            f"({kind.replace('_', ' ')}): {value:g} {UNITS[metric]}"
                        )
                        if usual:
                            point["baseline_mean"] = mean(usual)
                            line += f" · 14d: {mean(usual):g} {UNITS[metric]} (n={len(usual)})"
                        else:
                            line += f" · {labels['no_baseline']}"
                        evidence["comparisons"].append(point)
                        lines.append(line)
        for training_day in dates:
            if not any(p["training_day"] == str(training_day) for p in evidence["comparisons"]):
                lines.append(
                    f"{training_day + timedelta(days=query.day_offset)} · {query.metric_text}: —"
                )
    elif dates:
        bounds = LocalDayWindow.from_dates(
            body.timezone, baseline, end + timedelta(days=1 + query.day_offset), 110
        )
        history = fetch_metric_history(
            session,
            records_owner,
            Metric.SLEEP_DURATION,
            bounds,
            body.provider,
            include_overlap_context=True,
        )
        series = sleep_series(history, bounds)
        lines.append(f"{labels['usual']}: {baseline} – {start - timedelta(days=1)}")
        for training_day in dates:
            day = training_day + timedelta(days=query.day_offset)
            matched = False
            for provider in sorted({key[0] for key in series}):
                for kind in ("interval", "daily"):
                    values = series.get((provider, kind), {})
                    if day not in values:
                        continue
                    matched = True
                    seconds, onset = values[day]
                    usual = [pair for d, pair in values.items() if baseline <= d < start]
                    point = dict(
                        training_day=str(training_day),
                        day=str(day),
                        provider=provider,
                        kind=kind,
                        seconds=seconds,
                        baseline_n=len(usual),
                    )
                    info = [
                        f"{day} · {provider_name(provider)} · {labels[kind]}: "
                        f"{seconds / 3600:.2f} h"
                    ]
                    if usual:
                        average = mean(x[0] for x in usual)
                        point.update(baseline_seconds=average, shorter=seconds < average)
                        info.append(
                            f"{labels['usual']} {average / 3600:.2f} h (n={len(usual)}), "
                            f"Δ {(seconds - average) / 60:+.0f} min"
                        )
                        if check_later and seconds < average:
                            if onset is None:
                                info.append(labels["no_bedtime"])
                            else:
                                typical = mean(x[1] for x in usual)
                                point.update(
                                    sleep_start=clock_text(onset),
                                    usual_start=clock_text(typical),
                                    later=onset > typical,
                                )
                                info.append(
                                    f"{labels['start']} {clock_text(onset)}, "
                                    f"{labels['usual_start']} {clock_text(typical)} "
                                    f"({labels['later' if onset > typical else 'earlier']})"
                                )
                    else:
                        info.append(labels["no_baseline"])
                    evidence["comparisons"].append(point)
                    lines.append(" · ".join(info))
                    break
            if not matched:
                lines.append(f"{day} · {labels['missing']}")
    return WorkoutMetricReport(rows, "\n".join(lines), evidence, bool(evidence["comparisons"]))
