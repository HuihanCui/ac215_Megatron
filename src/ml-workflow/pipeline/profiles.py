"""Fixed, explicit training hardware profiles; selecting one never submits a cloud job."""

import argparse
from pathlib import Path

PROFILES = {
    "cpu": {
        "torch_variant": "cpu",
        "machine_type": "n1-standard-4",
        "accelerator_type": "none",
        "accelerator_count": "0",
        "prepare_machine_type": "n1-standard-4",
    },
    "l4": {
        "torch_variant": "cu132",
        "machine_type": "g2-standard-4",
        "accelerator_type": "NVIDIA_L4",
        "accelerator_count": "1",
        "prepare_machine_type": "n1-standard-8",
    },
}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, default="cpu")
    parser.add_argument("--github-output", required=True, type=Path)
    args = parser.parse_args(argv)
    with args.github_output.open("a") as stream:
        stream.write("".join(f"{key}={value}\n" for key, value in PROFILES[args.profile].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
