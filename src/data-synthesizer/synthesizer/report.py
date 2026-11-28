"""Checks of a finished synthetic version: schedule diversity, context, missingness, device bias.

    uv run synthetic-report --version synthetic-v0.3 --data-root ../../data --out checks.md

Reads the version's parquet files (observations are streamed by row group, so the 50,000-user
version fits in a laptop's memory) and prints a Markdown report. The same `schedule_summary`
writes the schedule statistics into the manifest when the version is built. `--baseline` adds
the previous version's manifest numbers (missingness events per user, mean device bias) next
to the new ones. Nothing here changes the data.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import yaml

from synthesizer.context import FIELDS
from synthesizer.versioning import load_config

BATCH_ROWS = 1_000_000
TOP_NAMES = 15


def schedule_summary(events: pd.DataFrame, user_ids: list, template_names: list[str]) -> dict:
    """Diversity of the LLM schedules: events per user (users without events count as 0),
    distinct event names, share of events that reuse a few-shot template name, durations."""
    per_user = events.groupby("user_id").size().reindex(user_ids, fill_value=0)
    names = Counter(events["name"])
    total = int(len(events))
    templates = set(template_names)
    reused = sum(count for name, count in names.items() if name in templates)
    quantiles = per_user.quantile([0.1, 0.5, 0.9]).to_dict() if len(per_user) else {}
    return {
        "users": int(len(per_user)),
        "users_without_events": int((per_user == 0).sum()),
        "events_total": total,
        "events_per_user": {
            "mean": round(float(per_user.mean()), 2) if len(per_user) else 0.0,
            "min": int(per_user.min()) if len(per_user) else 0,
            "p10": float(quantiles.get(0.1, 0)),
            "median": float(quantiles.get(0.5, 0)),
            "p90": float(quantiles.get(0.9, 0)),
            "max": int(per_user.max()) if len(per_user) else 0,
        },
        "distinct_event_names": len(names),
        "template_name_share": round(reused / total, 4) if total else 0.0,
        "mean_duration_days": round(float(events["duration_days"].mean()), 2) if total else 0.0,
        "top_event_names": dict(names.most_common(TOP_NAMES)),
    }


def context_summary(latent: pd.DataFrame) -> dict:
    """Share of user-days by context value, from the latent (ground-truth) daily table."""
    days = int(len(latent))
    out = {"user_days": days, "event_day_share": round(float(latent["event"].notna().mean()), 4)}
    for field in FIELDS:
        column = latent[f"context_{field}"]
        if field in ("stress", "workout"):
            shares = column.value_counts(normalize=True)
            out[field] = {k: round(float(v), 4) for k, v in shares.items()}
        elif field == "subjective_fatigue":
            out[field] = {"mean": round(float(column.mean()), 3)}
        else:
            out[field] = {"share": round(float(column.mean()), 4)}
    return out


def _local_dates(batch: pd.DataFrame) -> pd.Series:
    """The local calendar day each row starts on (one time zone per row)."""
    started = pd.to_datetime(batch["started_at"], utc=True)
    dates = pd.Series(pd.NaT, index=batch.index, dtype="object")
    for zone, part in started.groupby(batch["source_timezone"]):
        dates.loc[part.index] = part.dt.tz_convert(zone).dt.date
    return dates


def observed_days(path: Path) -> pd.DataFrame:
    """Distinct (user_id, metric, local date) triples of an observations file, streamed."""
    parts = []
    columns = ["user_id", "metric", "started_at", "source_timezone"]
    for batch in pq.ParquetFile(path).iter_batches(batch_size=BATCH_ROWS, columns=columns):
        frame = batch.to_pandas()
        frame["date"] = _local_dates(frame)
        parts.append(frame[["user_id", "metric", "date"]].drop_duplicates())
    if not parts:
        return pd.DataFrame(columns=["user_id", "metric", "date"])
    return pd.concat(parts, ignore_index=True).drop_duplicates()


def missingness_summary(folder: Path, users: pd.DataFrame, latent: pd.DataFrame) -> dict:
    """Per provider and metric: user-days with at least one observation against the user-days
    the provider covers; plus the planned missingness events per 1000 user-days."""
    latent_days = latent.groupby("user_id").size()
    events = pd.read_parquet(
        folder / "missingness_events.parquet", columns=["provider", "mechanism"]
    )
    out = {}
    for provider in ("healthkit", "google_health"):
        owners = users.loc[users["providers"].str.contains(provider), "user_id"]
        expected = int(latent_days.reindex(owners).fillna(0).sum())
        observed = observed_days(folder / f"observations_{provider}.parquet")
        per_metric = observed.groupby("metric").size()
        planned = events[events["provider"] == provider]["mechanism"].value_counts()
        out[provider] = {
            "users": int(len(owners)),
            "user_days": expected,
            "missing_day_share_by_metric": {
                metric: round(1 - min(1.0, int(count) / expected), 4) if expected else 1.0
                for metric, count in per_metric.sort_index().items()
            },
            "events_per_1000_user_days": {
                mechanism: round(1000 * int(count) / expected, 2) if expected else 0.0
                for mechanism, count in planned.sort_index().items()
            },
            # Comparable with earlier manifests, which record counts and users but not days.
            "events_per_user": {
                mechanism: round(int(count) / len(owners), 3) if len(owners) else 0.0
                for mechanism, count in planned.sort_index().items()
            },
        }
    return out


def bias_summary(folder: Path, latent: pd.DataFrame) -> dict:
    """Mean applied bias per provider and metric, and the residual check of synthetic-v0.2:
    Fitbit resting heart rate observation - latent - recorded bias should be zero-mean noise."""
    bias = pd.read_parquet(folder / "device_bias_daily.parquet")
    bias["date"] = pd.to_datetime(bias["date"]).dt.date
    means = {
        f"{provider}/{metric}": round(float(value), 4)
        for (provider, metric), value in bias.groupby(["provider", "metric"])["bias_total"]
        .mean()
        .items()
    }
    table = pq.read_table(
        folder / "observations_google_health.parquet",
        columns=["user_id", "metric", "value", "started_at", "source_timezone"],
        filters=[("metric", "=", "resting_heart_rate")],
    )
    rows = table.to_pandas()
    residual = {"rows": int(len(rows))}
    if len(rows):
        rows["date"] = _local_dates(rows)
        fitbit = bias["provider"] == "google_health"
        applied = bias[fitbit & (bias["metric"] == "resting_heart_rate")]
        merged = rows.merge(latent[["user_id", "date", "resting_hr"]], on=["user_id", "date"])
        merged = merged.merge(applied[["user_id", "date", "bias_total"]], on=["user_id", "date"])
        diff = merged["value"] - merged["resting_hr"] - merged["bias_total"]
        residual.update(
            matched=int(len(merged)),
            mean=round(float(diff.mean()), 4),
            sd=round(float(diff.std()), 4),
        )
    return {"mean_bias": means, "fitbit_resting_hr_residual": residual}


def summarize(folder: Path, manifest: dict | None, template_names: list[str]) -> dict:
    users = pd.read_parquet(folder / "users.parquet")
    latent = pd.read_parquet(folder / "latent_daily.parquet")
    latent["date"] = pd.to_datetime(latent["date"]).dt.date
    events = pd.read_parquet(folder / "context_events.parquet")
    excluded_path = folder / "excluded_users.json"
    excluded = json.loads(excluded_path.read_text()) if excluded_path.exists() else {}
    manifest = manifest or {}
    return {
        "version": manifest.get("version", folder.name),
        "git_commit": manifest.get("git_commit"),
        "users": int(len(users)),
        "users_by_cohort": {k: int(v) for k, v in users["cohort"].value_counts().items()},
        "users_excluded": len(excluded),
        "excluded_reasons": dict(Counter(e.split(":")[0] for e in excluded.values())),
        "schedules": schedule_summary(events, list(users["user_id"]), template_names),
        "context": context_summary(latent),
        "missingness": missingness_summary(folder, users, latent),
        "device_bias": bias_summary(folder, latent),
    }


def _table(rows: list[tuple], header: tuple) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return lines


def render_markdown(summary: dict, baseline: dict | None = None) -> str:
    s = summary
    lines = [f"# Checks of {s['version']}", ""]
    lines += [
        f"Built from commit `{s['git_commit']}`." if s.get("git_commit") else "No manifest read.",
        "",
        "## Cohort",
        "",
    ]
    cohort = [(k, v) for k, v in sorted(s["users_by_cohort"].items())]
    cohort.append(("excluded (no valid schedule)", s["users_excluded"]))
    lines += _table(cohort, ("Group", "Users"))
    sched = s["schedules"]
    lines += ["", "## Schedule diversity (LLM events)", ""]
    per = sched["events_per_user"]
    lines += _table(
        [
            ("users with a schedule", sched["users"] - sched["users_without_events"]),
            ("users without events", sched["users_without_events"]),
            ("events in total", sched["events_total"]),
            ("events per user (mean)", per["mean"]),
            (
                "events per user (min / p10 / median / p90 / max)",
                f"{per['min']} / {per['p10']} / {per['median']} / {per['p90']} / {per['max']}",
            ),
            ("distinct event names", sched["distinct_event_names"]),
            ("share of events using a template name", sched["template_name_share"]),
            ("mean duration (days)", sched["mean_duration_days"]),
        ],
        ("Statistic", "Value"),
    )
    lines += ["", f"Most frequent event names (top {TOP_NAMES}):", ""]
    lines += _table(list(sched["top_event_names"].items()), ("Name", "Events"))
    ctx = s["context"]
    lines += ["", "## Context distribution (share of user-days)", ""]
    rows = [("user-days", ctx["user_days"]), ("days inside an event", ctx["event_day_share"])]
    for field in ("stress", "workout"):
        rows += [(f"{field} = {k}", v) for k, v in ctx[field].items()]
    rows += [
        ("travel", ctx["travel"]["share"]),
        ("illness", ctx["illness"]["share"]),
        ("subjective fatigue (mean, 0-10)", ctx["subjective_fatigue"]["mean"]),
    ]
    lines += _table(rows, ("Context", "Share"))
    lines += ["", "## Missingness", ""]
    for provider, block in s["missingness"].items():
        lines += [f"{provider}: {block['users']} users, {block['user_days']} user-days", ""]
        lines += _table(
            list(block["missing_day_share_by_metric"].items()),
            ("Metric", "Share of days without a value"),
        )
        lines += [""]
        rows = []
        base = (baseline or {}).get("stats", {}).get("missingness_events", {})
        base_cohorts = (baseline or {}).get("stats", {}).get("users_by_cohort", {})
        # Earlier manifests count events per provider; their users per provider are the
        # provider's own cohort plus the paired cohort.
        base_users = base_cohorts.get(
            "apple_watch_only" if provider == "healthkit" else "fitbit_only", 0
        ) + base_cohorts.get("paired", 0)
        for mechanism, rate in block["events_per_1000_user_days"].items():
            row = [mechanism, rate, block["events_per_user"][mechanism]]
            if baseline:
                count = base.get(f"{provider}/{mechanism}")
                row.append(round(count / base_users, 3) if count and base_users else "-")
            rows.append(tuple(row))
        header = ("Mechanism", "Events per 1000 user-days", "Events per user")
        if baseline:
            header += (f"{baseline.get('version')} events per user",)
        lines += _table(rows, header)
        lines += [""]
    lines += ["## Device bias", ""]
    base_bias = (baseline or {}).get("stats", {}).get("mean_device_bias", {})
    rows = []
    for key, value in s["device_bias"]["mean_bias"].items():
        rows.append((key, value, base_bias.get(key, "-")) if baseline else (key, value))
    header = ("Provider/metric", "Mean applied bias")
    if baseline:
        header += (f"{baseline.get('version')}",)
    lines += _table(rows, header)
    res = s["device_bias"]["fitbit_resting_hr_residual"]
    lines += [
        "",
        "Fitbit resting heart rate: observation - latent - recorded bias over "
        f"{res.get('matched', 0)} matched days: mean {res.get('mean', '-')} bpm, "
        f"SD {res.get('sd', '-')} bpm (expected: zero mean, the configured noise SD).",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--version", default=os.environ.get("SYNTHETIC_DATA_VERSION"))
    parser.add_argument("--data-root", default=os.environ.get("DATA_ROOT", "data"))
    parser.add_argument("--baseline", help="manifest of an earlier version to compare with")
    parser.add_argument("--out", help="write the Markdown report here (default: stdout)")
    parser.add_argument("--json", help="also write the raw numbers as JSON")
    args = parser.parse_args(argv)
    if not args.version:
        parser.error("--version or SYNTHETIC_DATA_VERSION is required")
    root = Path(args.data_root)
    folder = root / "synthetic" / args.version
    if not folder.is_dir():
        parser.error(f"{folder} does not exist")
    manifest_path = root / "manifests" / f"{args.version}.yaml"
    manifest = yaml.safe_load(manifest_path.read_text()) if manifest_path.exists() else None
    if not os.environ.get("CONFIG_DIR") and not Path("/configs").is_dir():
        os.environ["CONFIG_DIR"] = str(Path(__file__).resolve().parents[3] / "configs")
    templates = [t["name"] for t in load_config("context_generation.yaml")["seed_library"]]
    summary = summarize(folder, manifest, templates)
    baseline = yaml.safe_load(Path(args.baseline).read_text()) if args.baseline else None
    text = render_markdown(summary, baseline)
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=2, default=str))
    if args.out:
        Path(args.out).write_text(text)
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
