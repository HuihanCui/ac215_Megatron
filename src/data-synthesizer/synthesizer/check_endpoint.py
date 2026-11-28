"""Check the context LLM endpoint before a full synthetic build.

    uv run context-llm-check            # probe + one schedule
    uv run context-llm-check --sample 48   # also 48 distinct schedules in parallel, timed

Uses the real client, config, prompts and schema (configs/context_generation.yaml with
CONTEXT_LLM_BASE_URL, CONTEXT_LLM_API_KEY, CONTEXT_LLM_CONCURRENCY from the environment), but a
throw-away cache, so nothing is written into a data version. The timed sample gives the only
reliable throughput number for the endpoint: the full-run estimate printed at the end is
(users / sample size) x the sample's wall time, with the same concurrency.
"""

import argparse
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

from synthesizer import cli, context
from synthesizer.versioning import load_config

SAMPLE_FIELDS = {
    "sex": "F",
    "conditions": "none",
    "medications": "none",
    "start_weekday": "Monday",
    "exercise_days_per_week": 2.0,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sample", type=int, default=0, help="distinct schedules to time")
    parser.add_argument("--users", type=int, default=50000, help="users in the planned run")
    parser.add_argument("--n-days", type=int, default=60)
    parser.add_argument(
        "--no-schema",
        action="store_true",
        help="send no JSON schema (plain JSON mode) to measure the cost of structured output",
    )
    args = parser.parse_args(argv)
    # Outside a container CONFIG_DIR is unset and /configs does not exist: use the repository's.
    if not os.environ.get("CONFIG_DIR") and not Path("/configs").is_dir():
        os.environ["CONFIG_DIR"] = str(Path(__file__).resolve().parents[3] / "configs")
    cfg = load_config("context_generation.yaml")
    if args.no_schema:
        cfg["llm"]["structured_output"] = False
    base_url = (os.environ.get("CONTEXT_LLM_BASE_URL") or "").strip()
    if not base_url:
        print("CONTEXT_LLM_BASE_URL is not set", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as folder:
        client = context.LLMClient(
            base_url,
            cfg["llm"],
            {},
            Path(folder) / "cache.jsonl",
            api_key=(os.environ.get("CONTEXT_LLM_API_KEY") or "").strip() or None,
        )
        reason = client.unavailable_reason()
        if reason:
            print(f"endpoint not usable: {reason}", file=sys.stderr)
            return 1
        mode = "json schema" if cfg["llm"].get("structured_output", True) else "plain JSON"
        print(
            f"endpoint ok: {base_url} serves {cfg['llm']['model']} "
            f"({cfg['llm']['backend']}, {mode})"
        )
        examples = [
            context.validate_template(t, cfg["schema"])["name"] for t in cfg["seed_library"]
        ]
        started = time.perf_counter()
        events = context.per_user_schedule(
            client, cfg, {"age": 40, **SAMPLE_FIELDS}, args.n_days, examples
        )
        print(f"one schedule in {time.perf_counter() - started:.1f} s: {len(events)} events")
        print(json.dumps(events[:3], indent=2))
        if args.sample:
            workers = cli.llm_workers(cfg)
            jobs = [
                (f"sample-{i}", {"age": 20 + i % 60, **SAMPLE_FIELDS}, args.n_days - i % 30)
                for i in range(args.sample)
            ]
            started = time.perf_counter()
            schedules, failures = context.schedule_users(client, cfg, jobs, examples, workers)
            elapsed = time.perf_counter() - started
            batches = math.ceil(args.users / args.sample)
            print(
                f"{len(schedules)} ok, {len(failures)} failed in {elapsed:.1f} s with "
                f"{workers} workers -> about {batches * elapsed / 3600:.1f} h for "
                f"{args.users} users at this rate"
            )
            for user_id, error in failures.items():
                print(f"  {user_id}: {error}")
            client.close()
            return 1 if failures else 0
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
