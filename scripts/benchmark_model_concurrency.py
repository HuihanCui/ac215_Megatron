"""Bounded concurrent synthetic API validation through a loopback endpoint."""

import argparse
import json
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from benchmark_model_serving import call, require_synthetic, summarize


def identities(api_url, paths):
    """Require distinct authenticated synthetic users before any inference request."""
    users = []
    seen = set()
    for path in paths:
        token = json.loads(path.read_text())["token"]
        identity = call(api_url, "/v1/me", token)
        require_synthetic(identity)
        user = identity.get("id")
        if not user or user in seen:
            raise ValueError("Provide distinct synthetic users for concurrent validation")
        seen.add(user)
        users.append(token)
    return users


def batch(api_url, tokens, question, expected_model, expected_writer):
    """Release exactly one independent request per worker at the same barrier."""
    gate = threading.Barrier(len(tokens))
    origin = time.perf_counter()

    def ask(index, token):
        gate.wait(timeout=10)
        started = time.perf_counter()
        try:
            result = call(
                api_url,
                "/v1/assistant/ask",
                token,
                {"question": question, "timezone": "America/New_York"},
            )
            entry = summarize(
                result, (time.perf_counter() - started) * 1000, expected_model, expected_writer
            )
        except Exception as exc:
            # Never persist HTTP bodies or credentials in failure summaries.
            entry = {"accepted": False, "error_type": type(exc).__name__}
            code = getattr(exc, "code", None)
            if isinstance(code, int):
                entry["http_status"] = code
        finished = time.perf_counter()
        entry.update(
            user_index=index,
            started_ms=(started - origin) * 1000,
            finished_ms=(finished - origin) * 1000,
        )
        return entry

    with ThreadPoolExecutor(max_workers=len(tokens)) as pool:
        futures = [pool.submit(ask, index, token) for index, token in enumerate(tokens)]
        results = [future.result() for future in futures]
    elapsed = (time.perf_counter() - origin) * 1000
    return {
        "concurrency": len(tokens),
        "started_monotonic_seconds": origin,
        "wall_ms": elapsed,
        "accepted": sum(item["accepted"] for item in results),
        "requests": results,
    }


def run(args):
    if urlsplit(args.api_url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Use a loopback synthetic API or authenticated tunnel")
    if ".local" not in args.output.resolve().parts:
        raise ValueError("Evidence must stay under an ignored .local directory")
    if len(args.credentials) < max(args.concurrency):
        raise ValueError("One credential per concurrent synthetic user is required")
    tokens = identities(args.api_url, args.credentials)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "question": args.question,
        "repeats": args.repeats,
        "warmup": [],
        "measured": [],
        "limitations": [
            "Small bounded validation, not a sustained production load test.",
            "Repeated prompts can benefit from prefix caching; cache state is not reset.",
            "Client overlap does not alone prove simultaneous GPU scheduling.",
        ],
    }

    def save():
        args.output.write_text(json.dumps(report, indent=2) + "\n")

    # Check each identity and model path at baseline before introducing contention.
    for token in tokens:
        result = batch(
            args.api_url, [token], args.question, args.expected_model, args.expected_writer
        )
        report["warmup"].append(result)
        save()
        if result["accepted"] != 1:
            raise ValueError("Real-model warmup failed; inspect local evidence")
    for concurrency in args.concurrency:
        for iteration in range(args.repeats):
            result = batch(
                args.api_url,
                tokens[:concurrency],
                args.question,
                args.expected_model,
                args.expected_writer,
            )
            result["iteration"] = iteration
            report["measured"].append(result)
            save()
    report["summary"] = []
    for concurrency in args.concurrency:
        groups = [r for r in report["measured"] if r["concurrency"] == concurrency]
        requests = [r for group in groups for r in group["requests"]]
        latencies = [r["client_ms"] for r in requests if "client_ms" in r]
        report["summary"].append(
            {
                "concurrency": concurrency,
                "requests": len(requests),
                "accepted": sum(r["accepted"] for r in requests),
                "median_client_ms": statistics.median(latencies) if latencies else None,
                "max_client_ms": max(latencies) if latencies else None,
                "accepted_per_second": sum(r["accepted"] for r in requests)
                / (sum(g["wall_ms"] for g in groups) / 1000),
            }
        )
    save()
    print(json.dumps(report["summary"], indent=2))
    if any(r["accepted"] != r["requests"] for r in report["summary"]):
        raise ValueError("Concurrent real-model acceptance failed; inspect local evidence")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://127.0.0.1:8004")
    parser.add_argument("--credentials", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--question", required=True)
    parser.add_argument("--expected-model", required=True)
    parser.add_argument("--expected-writer", required=True)
    parser.add_argument("--concurrency", type=int, nargs="+", choices=[1, 2, 4], default=[1, 2, 4])
    parser.add_argument("--repeats", type=int, choices=range(1, 6), default=3)
    run(parser.parse_args())
