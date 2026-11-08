"""Deploy the separate single-owner pilot with application-token authentication.

Cloud Run invocation is public for this service only. Every data/tool/assistant route still
requires a revocable HealthOps token. This is not Google login or a public signup system.
"""

import argparse
import json
import shlex
import subprocess
from pathlib import Path

from deploy import command as synthetic_command


def command(config):
    project = config.get("project", "")
    if (
        config.get("service") != "healthops-personal-api"
        or config.get("database_secret") != "healthops-personal-database-url"
        or config.get("service_account")
        != f"healthops-personal-run@{project}.iam.gserviceaccount.com"
    ):
        raise ValueError(
            "Personal deployment requires its dedicated service, secret and runtime identity"
        )
    result = synthetic_command(config)
    return [
        "--allow-unauthenticated"
        if arg == "--no-allow-unauthenticated"
        else arg.replace(
            "HEALTHOPS_DATA_MODE=synthetic", "HEALTHOPS_DATA_MODE=personal"
        )
        for arg in result
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    cmd = command(json.loads(args.config.read_text()))
    if args.apply:
        subprocess.run(cmd, check=True)
    else:
        print(shlex.join(cmd))


if __name__ == "__main__":
    main()
