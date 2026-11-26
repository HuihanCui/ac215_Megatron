"""Measure serial synthetic API questions; never substitute scripted model results."""

import argparse
import hashlib
import json
import statistics
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener


def call(base, path, token, body=None):
    request = Request(
        base.rstrip("/") + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
    )
    with build_opener(ProxyHandler({})).open(request, timeout=160) as response:
        return json.load(response)


def require_synthetic(identity):
    if identity.get("data_mode") != "synthetic":
        raise ValueError("Benchmark requires a synthetic API identity")


def summarize(result, elapsed, expected_model, expected_writer):
    valid = (
        result.get("status") == "answered"
        and result.get("completion_status") == "complete"
        and result.get("narrative_status") == "generated"
        and (result.get("model") or {}).get("name") == expected_model
        and (result.get("narrative_model") or {}).get("name") == expected_writer
        and bool(result.get("cards"))
    )
    return {
        "accepted": valid,
        "status": result.get("status"),
        "completion_status": result.get("completion_status"),
        "narrative_status": result.get("narrative_status"),
        "client_ms": elapsed,
        "timing": result.get("timing"),
        "model": result.get("model"),
        "writer": result.get("narrative_model"),
        "card_count": len(result.get("cards") or []),
        "cards_sha256": hashlib.sha256(
            json.dumps(result.get("cards"), sort_keys=True).encode()
        ).hexdigest(),
    }


def run(args):
    if urlsplit(args.api_url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Use a loopback synthetic API or an authenticated SSH tunnel")
    if ".local" not in args.output.resolve().parts:
        raise ValueError("Benchmark evidence must stay under an ignored .local directory")
    token = json.loads(args.credentials.read_text())["token"]
    require_synthetic(call(args.api_url, "/v1/me", token))
    end = date.fromisoformat(args.end_date)
    questions = [
        f"How did my resting heart rate change from {end - timedelta(days=6)} to {end}?",
        f"Show my steps from {end - timedelta(days=6)} to {end}.",
    ]
    report = {
        "label": args.label,
        "concurrency": 1,
        "repeats": args.repeats,
        "timezone": "America/New_York",
        "questions": questions,
        "warmup": [],
        "measured": [],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for iteration in range(args.repeats + 1):
        for index, question in enumerate(questions):
            started = time.perf_counter()
            result = call(
                args.api_url,
                "/v1/assistant/ask",
                token,
                {"question": question, "timezone": report["timezone"]},
            )
            entry = summarize(
                result,
                (time.perf_counter() - started) * 1000,
                args.expected_model,
                args.expected_writer,
            )
            entry.update(iteration=iteration, question_index=index)
            report["warmup" if iteration == 0 else "measured"].append(entry)
            args.output.write_text(json.dumps(report, indent=2) + "\n")
            if not entry["accepted"]:
                raise ValueError(
                    "Real model response failed the acceptance contract; inspect local evidence"
                )
    latencies = [item["client_ms"] for item in report["measured"]]
    report["summary"] = {
        "samples": len(latencies),
        "median_client_ms": statistics.median(latencies),
        "min_client_ms": min(latencies),
        "max_client_ms": max(latencies),
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://127.0.0.1:8001")
    parser.add_argument("--credentials", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--expected-model", required=True)
    parser.add_argument("--expected-writer", required=True)
    parser.add_argument("--repeats", type=int, choices=range(1, 5), default=3)
    run(parser.parse_args())
