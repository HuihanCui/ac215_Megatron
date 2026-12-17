"""Run the live assistant evaluation and summarize it with eval/stats.py.

Every live case (90 tool questions, 5 compound questions, 18 multilingual journeys, 10
workout-date journeys and 10 conditional analyses) goes through the authenticated API with
the model under evaluation, each on its own synthetic account in the dedicated test database.
Per-case rows, a summary, a Markdown table and aggregate stage timings (stages.json)
are written to .local/eval/live-<timestamp>/, never committed.

The model comes from the environment (tests/conftest.py): HEALTHOPS_EVAL_MODEL_BACKEND
(default vertex), HEALTHOPS_EVAL_MODEL_NAME (default google/gemini-3.5-flash-lite) and either
HEALTHOPS_EVAL_VERTEX_PROJECT with Application Default Credentials (vertex; Vertex AI bills
every run) or HEALTHOPS_EVAL_MODEL_BASE_URL (ollama, vllm, openai_compatible).
HEALTHOPS_EVAL_MODEL_THINKING=false turns reasoning off where the backend supports it.
HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED=true enables the optional writer on eligible answers.
Requires HEALTHOPS_TEST_DATABASE_URL (database healthops_test). Project-reference cases also
need HEALTHOPS_KNOWLEDGE_EMBEDDING_BASE_URL (the Ollama embedder) and reconciliation cases
HEALTHOPS_RECONCILE_MODEL_DIR.

    uv run python scripts/eval_live.py --check          # report the settings; call nothing
    uv run python scripts/eval_live.py                  # the full run
    uv run python scripts/eval_live.py -k conditional   # a subset (pytest -k expression)

Failed cases do not change the exit status: whether a run is good enough is decided by
eval/gate.py against the baseline. The exit status is 0 when every selected case ran and was
recorded, 3 when cases are missing from a full run, and pytest's own status (2 or more) when
the test session itself broke.
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval.stage_timings import summarize_stages  # noqa: E402
from eval.stats import markdown, summarize  # noqa: E402

LIVE_TESTS = {
    "journal_tool_questions": ("tests/test_journal_banks_live.py::test_live_tool_question", 90),
    "journal_multitool": ("tests/test_journal_banks_live.py::test_live_compound_question", 5),
    "multilingual_journeys": ("tests/test_multilingual_journeys.py::test_live_journey", 18),
    "workout_metric": ("tests/test_workout_metric_journeys.py::test_workout_metric", 10),
    "conditional_analysis": ("tests/test_conditional_analysis.py::test_live_conditional_case", 10),
}
OPTIONAL = {
    "HEALTHOPS_KNOWLEDGE_EMBEDDING_BASE_URL": "lookup_reference",
    "HEALTHOPS_RECONCILE_MODEL_DIR": "reconcile_devices",
}


def check() -> tuple[list[str], list[str]]:
    """Missing required settings, and test-name keywords to skip for missing optional ones."""
    missing, skipped = [], []
    url = os.environ.get("HEALTHOPS_TEST_DATABASE_URL")
    if not url or make_url(url).database != "healthops_test":
        missing.append("HEALTHOPS_TEST_DATABASE_URL (database healthops_test)")
    if model_backend() == "vertex":
        if not os.environ.get("HEALTHOPS_EVAL_VERTEX_PROJECT"):
            missing.append("HEALTHOPS_EVAL_VERTEX_PROJECT")
    elif not os.environ.get("HEALTHOPS_EVAL_MODEL_BASE_URL"):
        missing.append("HEALTHOPS_EVAL_MODEL_BASE_URL")
    for name, keyword in OPTIONAL.items():
        if not os.environ.get(name):
            skipped.append(keyword)
    return missing, skipped


def model_backend() -> str:
    return os.environ.get("HEALTHOPS_EVAL_MODEL_BACKEND", "vertex")


def model_name() -> str:
    return os.environ.get("HEALTHOPS_EVAL_MODEL_NAME", "google/gemini-3.5-flash-lite")


def writer_settings() -> dict:
    """Mirror the live fixtures' Settings and build_assistant's writer fallback, without URLs."""
    from healthops.config import Settings

    settings = Settings(_env_file=ROOT / ".env")
    writer = settings.assistant_writer_model_name
    return {
        "narrative_enabled": settings.assistant_narrative_enabled,
        "writer_backend": (settings.assistant_writer_model_backend if writer else None)
        or model_backend(),
        "writer_model": writer or model_name(),
        "narrative_timeout_seconds": settings.assistant_narrative_timeout_seconds,
    }


def revision() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT
    )
    dirty = subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT).returncode != 0
    return result.stdout.strip() + ("+uncommitted" if dirty else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report settings and exit")
    parser.add_argument("-k", dest="select", help="pytest -k expression for a subset")
    parser.add_argument("--out", type=Path, help="output directory (default .local/eval/live-*)")
    parser.add_argument(
        "--allow-missing",
        action="store_true",
        help="run without the knowledge base or reconciliation model, excluding their cases",
    )
    args = parser.parse_args()
    missing, skipped = check()
    print(f"model    {model_backend()} {model_name()}")
    writer = writer_settings()
    if writer["narrative_enabled"]:
        print(
            f"writer   {writer['writer_backend']} {writer['writer_model']} "
            f"({writer['narrative_timeout_seconds']}s)"
        )
    else:
        print("writer   disabled")
    for name in missing:
        print(f"missing  {name}")
    for keyword in skipped:
        print(
            f"optional {keyword} cases need {next(k for k, v in OPTIONAL.items() if v == keyword)}"
        )
    if args.check:
        return 1 if missing else 0
    if missing or (skipped and not args.allow_missing):
        print("Not running. Provide the settings above (or --allow-missing for optional ones).")
        return 2

    out = args.out or ROOT / ".local/eval" / f"live-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    out.mkdir(parents=True, exist_ok=True)
    env = os.environ | {
        "HEALTHOPS_DATABASE_URL": os.environ["HEALTHOPS_TEST_DATABASE_URL"],
        "HEALTHOPS_ENVIRONMENT": "local",
        "HEALTHOPS_EVAL_RESULTS": str(out / "cases.jsonl"),
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True
    )
    if "lookup_reference" not in skipped:
        # Project documents only: the reference questions ask about HealthOps itself.
        subprocess.run(
            [sys.executable, "scripts/knowledge/ingest.py", "--only", "own"],
            cwd=ROOT,
            env=env,
            check=True,
        )
    selection = [args.select] if args.select else []
    selection += [f"not {keyword}" for keyword in skipped]
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    command += [test for test, _ in LIVE_TESTS.values()]
    if selection:
        command += ["-k", " and ".join(f"({part})" for part in selection)]
    started = datetime.now(UTC)
    tests = subprocess.run(command, cwd=ROOT, env=env)

    results = out / "cases.jsonl"
    if not results.exists():
        print("No live case ran; nothing to summarize.")
        return tests.returncode or 1
    rows = [json.loads(line) for line in results.read_text().splitlines()]
    from healthops.assistant.prompts import PROMPT_VERSION
    from healthops.assistant.routing import RequestSpec

    summary = summarize(rows) | {
        "revision": revision(),
        "started_at": started.isoformat(),
        "backend": model_backend(),
        "model": model_name(),
        "thinking": os.environ.get("HEALTHOPS_EVAL_MODEL_THINKING"),
        **writer,
        "prompt_version": PROMPT_VERSION,
        "router_version": RequestSpec.model_fields["router_version"].default,
        "cases_in_banks": sum(size for _, size in LIVE_TESTS.values()),
        "excluded": skipped,
        "selection": args.select,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "stages.json").write_text(json.dumps(summarize_stages(rows), indent=2) + "\n")
    table = markdown(summary)
    (out / "summary.md").write_text(table + "\n")
    print(table)
    print(f"recorded {summary['cases']} of {summary['cases_in_banks']} cases; outputs in {out}")
    if tests.returncode not in (0, 1):
        return tests.returncode
    if not (args.select or skipped) and summary["cases"] < summary["cases_in_banks"]:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
