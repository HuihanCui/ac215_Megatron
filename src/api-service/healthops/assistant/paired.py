"""Within-source descriptive metric comparisons, scoped to returned cards."""

from datetime import date, timedelta
from itertools import combinations
from statistics import StatisticsError, correlation

from healthops.assistant.cards import build_cards
from healthops.assistant.presentation import provider_name


def pair_cards(cards, next_day=False):
    """Compare distinct metrics from one channel, at most one observation per date."""
    result = []
    daily = [card for card in cards if card.kind == "daily_table"]
    for x, y in combinations(daily, 2):
        if x.provider != y.provider or x.metric == y.metric:
            continue
        if y.metric == "sleep_duration":
            x, y = y, x
        if next_day and x.metric != "sleep_duration":
            continue

        def observations(card):
            rows = {}
            for row in card.rows:
                key = date.fromisoformat(str(row.date))
                if key in rows:
                    rows[key] = None
                else:
                    rows[key] = row if row.quality == "value" else None
            return {key: row for key, row in rows.items() if row is not None}

        left, right = observations(x), observations(y)
        points, kinds = [], set()
        for day, row in sorted(left.items()):
            other_day = day + timedelta(days=int(next_day))
            other = right.get(other_day)
            if other is None:
                continue
            points.append(
                dict(
                    date=str(day),
                    y_date=str(other_day),
                    x=float(row.value) / (3600 if x.unit == "s" else 1),
                    y=float(other.value) / (3600 if y.unit == "s" else 1),
                )
            )
            kinds.add((row.kind, other.kind))
        r = None
        if len(points) >= 3 and len(kinds) == 1:
            try:
                r = round(correlation([p["x"] for p in points], [p["y"] for p in points]), 2)
            except StatisticsError:
                pass
        result.append(
            dict(
                provider=x.provider,
                metric=y.metric,
                x_metric=x.metric,
                y_metric=y.metric,
                x_unit="h" if x.unit == "s" else x.unit,
                y_unit="h" if y.unit == "s" else y.unit,
                points=points,
                r=r,
                window_days=len({str(row.date) for row in x.rows + y.rows}),
                x_days=len(left),
                y_days=len(right),
                alignment="next_day" if next_day else "same_day",
                evidence_ids=[x.evidence_id, y.evidence_id],
            )
        )
    return result


def explain_pairs(state, next_day=False, providers=None, metric_pairs=None):
    """Describe within-source pairs; optionally only some providers or metric pairs."""
    pairs = pair_cards(build_cards(state.evidence), next_day)
    if providers is not None:
        pairs = [series for series in pairs if series["provider"] in providers]
    if metric_pairs is not None:
        pairs = [s for s in pairs if frozenset((s["x_metric"], s["y_metric"])) in metric_pairs]
    state.paired_analysis = {"series": pairs, "reference": None, "agent_status": "not_run"}
    summaries = []
    for series in pairs:
        count = len(series["points"])
        r = series["r"]
        provider = provider_name(series["provider"])
        x = series["x_metric"].replace("_", " ")
        y = series["y_metric"].replace("_", " ")
        label = f"{provider} {x} and {y}"
        if not count:
            detail = "there were no dates with both measurements"
        elif count == 1:
            point = series["points"][0]
            detail = (
                f"{x} was {point['x']:g} {series['x_unit']} and "
                f"{y} was {point['y']:g} {series['y_unit']}. "
                "One observation cannot show an association"
            )
        elif r is None:
            points = series["points"]
            x_values = [point["x"] for point in points]
            y_values = [point["y"] for point in points]
            detail = (
                f"{x} ranged from {min(x_values):g} to {max(x_values):g} {series['x_unit']} and "
                f"{y} from {min(y_values):g} to {max(y_values):g} {series['y_unit']}. "
                "These observations do not support a correlation estimate"
            )
            if count > 1:
                constant = [
                    name for name, values in ((x, x_values), (y, y_values)) if len(set(values)) == 1
                ]
                if constant:
                    detail += "; " + " and ".join(constant) + " stayed constant"
        else:
            if abs(r) < 0.2:
                pattern = "there was little apparent linear relationship"
            elif r > 0:
                pattern = f"higher {x} tended to coincide with higher {y}"
            else:
                pattern = f"higher {x} tended to coincide with lower {y}"
            detail = f"{pattern} (Pearson r = {r:.2f})"
            if count < 7:
                detail += (
                    ". With so few observations, one day can change this pattern substantially"
                )
        days = "day" if count == 1 else "days"
        summaries.append(f"Across {count} paired {days} in your {label} records, {detail}.")
    state.answer = " ".join(summaries) or "No comparable same-source records for these metrics."
    if next_day:
        state.answer += " Each sleep date is paired with the following local date."
    state.answer += " These observations cannot establish cause."
