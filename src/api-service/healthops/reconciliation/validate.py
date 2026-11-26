"""Load a candidate with the serving code and exercise a fixed synthetic window.

Run in the candidate API image before publication. This is a runtime compatibility check;
the training promotion gate independently establishes validation quality and provenance.
"""

import argparse
import json
from datetime import date, timedelta

from healthops.reconciliation.model import METRICS, TransformerPredictor


def validate(folder):
    predictor = TransformerPredictor(str(folder))
    first = date(2026, 1, 1)
    days = [first + timedelta(days=i) for i in range(predictor.window_days)]
    values = {"sleep_duration": 25200.0, "steps": 7000.0, "resting_heart_rate": 65.0}
    readings = {
        (day, metric, provider): value
        for day in days
        for metric, value in values.items()
        for provider in ("healthkit", "google_health")
    }
    for metric in METRICS:
        quantiles = predictor.predict(days, readings, first, metric)
        if len(quantiles) != 3 or not 0 <= quantiles[0] <= quantiles[1] <= quantiles[2]:
            raise ValueError("Candidate failed the synthetic serving check")
    return {
        "runtime_verified": True,
        "model_version": predictor.version,
        "data_version": predictor.data_version,
        "artifact_sha256": predictor.artifact_sha256,
        "window_days": predictor.window_days,
        "metrics_checked": list(METRICS),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True)
    args = parser.parse_args(argv)
    print(json.dumps(validate(args.model_dir), allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
