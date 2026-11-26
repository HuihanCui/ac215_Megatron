"""Image/runtime hardware agreement without submitting jobs or obtaining credentials."""

import pytest

from pipeline import profiles, submit
from pipeline.pipeline import worker_pool


@pytest.mark.parametrize("name", ["cpu", "l4"])
def test_profile_outputs_match_the_submitted_worker_hardware(tmp_path, name):
    output = tmp_path / "output"
    assert profiles.main(["--profile", name, "--github-output", str(output)]) == 0
    config = dict(line.split("=", 1) for line in output.read_text().splitlines())
    args = submit.parse_args(
        [
            "--machine-type",
            config["machine_type"],
            "--accelerator-type",
            config["accelerator_type"],
            "--accelerator-count",
            config["accelerator_count"],
            "--prepare-machine-type",
            config["prepare_machine_type"],
        ]
    )
    params = submit.parameters(args, "synthetic-fixture", "")
    pool = worker_pool(
        "fixture",
        [],
        {},
        params["machine_type"],
        params["accelerator_type"],
        params["accelerator_count"],
    )[0]
    spec = pool["machine_spec"]
    assert spec["accelerator_count"] == (0 if name == "cpu" else 1)
    assert spec["accelerator_type"] == (
        "ACCELERATOR_TYPE_UNSPECIFIED" if name == "cpu" else "NVIDIA_L4"
    )
    assert config["torch_variant"] == ("cpu" if name == "cpu" else "cu132")
    assert params["prepare_machine_type"] == config["prepare_machine_type"]
    assert not args.smoke and args.users == 0 and args.windows == "14,30"


def test_unknown_hardware_fails_before_writing_outputs(tmp_path):
    output = tmp_path / "output"
    with pytest.raises(SystemExit):
        profiles.main(["--profile", "unapproved-large-gpu", "--github-output", str(output)])
    assert not output.exists()


def test_default_profile_uses_cpu_and_preserves_existing_step_outputs(tmp_path):
    output = tmp_path / "output"
    output.write_text("previous=preserved\n")
    profiles.main(["--github-output", str(output)])
    text = output.read_text()
    assert text.startswith("previous=preserved\n")
    assert "torch_variant=cpu\n" in text and "accelerator_count=0\n" in text
