"""Run one synthetic question through the browser gateway and the real model server."""

import json
import os
from datetime import date, timedelta
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

CHECKPOINT_SHA = "aa0ade6eaac5c5c8f03a235268442afa66f38e90a630782517727e6c655c5fef"

BASE = "http://127.0.0.1:3000"
WRITER = "healthops-writer-focused16-step32:q4_K_M"


def request(path, body=None, token=None):
    headers = {
        "Origin": BASE,
        "X-HealthOps-Demo": "connect",
        "Content-Type": "application/json",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
    )
    with build_opener(ProxyHandler({})).open(
        req, timeout=float(os.getenv("WEB_DEMO_SMOKE_TIMEOUT", "160"))
    ) as response:
        return json.load(response)


def main():
    config = request("/demo-config")
    token = request("/demo-session", {})["token"]
    identity = request("/api/v1/me", token=token)
    if identity.get("data_mode") != "synthetic":
        raise ValueError("Synthetic identity required")
    end = date.fromisoformat(config["end_date"])
    reconciliation = request(
        f"/api/v1/tools/reconcile?metric=resting_heart_rate&date={end}&timezone=America%2FNew_York",
        token=token,
    )
    if reconciliation.get("artifact_sha256") != CHECKPOINT_SHA or reconciliation.get("q50") is None:
        raise ValueError("The accepted reconciliation checkpoint did not return an estimate")
    question = f"How did my resting heart rate change from {end - timedelta(days=6)} to {end}?"
    print(
        "Checking one real-model question through the web gateway "
        "(CPU inference can take several minutes).",
        flush=True,
    )
    result = request(
        "/api/v1/assistant/ask",
        {"question": question, "timezone": config["timezone"]},
        token,
    )
    summary = {
        "question": question,
        "reconciliation_model": reconciliation["model_version"],
        "status": result.get("status"),
        "completion_status": result.get("completion_status"),
        "narrative_status": result.get("narrative_status"),
        "model": result.get("model", {}).get("name"),
        "writer": (result.get("narrative_model") or {}).get("name"),
        "cards": len(result.get("cards", [])),
        "api_ms": (result.get("timing") or {}).get("total_ms"),
    }
    output = (
        Path(os.environ["WEB_DEMO_SMOKE_OUTPUT"])
        if "WEB_DEMO_SMOKE_OUTPUT" in os.environ
        else Path(__file__).resolve().parents[1] / ".local/web-demo/smoke.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    if not (
        summary["status"] == "answered"
        and summary["completion_status"] == "complete"
        and summary["model"] == os.environ.get("WEB_DEMO_MODEL_NAME", "qwen3:8b")
        and summary["writer"] == os.environ.get("WEB_DEMO_WRITER_MODEL_NAME", WRITER)
        and summary["narrative_status"] == "generated"
        and summary["cards"] >= 1
    ):
        raise ValueError("Real model smoke did not meet the expected contract")
    print("Real-model smoke passed. Open http://localhost:3000 to enter the demo automatically.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(
            f"Demo smoke failed ({type(exc).__name__}). Inspect local model readiness "
            "and .local/web-demo/smoke.json; the demo remains running."
        )
        raise SystemExit(1) from None
