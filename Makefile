# HealthOps data pipeline shortcuts. Run from the repository root.
#   make run        whole data pipeline in containers (raw -> canonical -> synthetic)
#   make dvc-track  version every built dataset with DVC and push it to the DVC remote
#   make dvc-pull   fetch the datasets that the committed .dvc pointers describe

# The commit (with -dirty when there are uncommitted changes) is written into every manifest.
GIT_COMMIT := $(shell git describe --always --dirty 2>/dev/null || echo unknown)
HOST_UID := $(shell id -u)
HOST_GID := $(shell id -g)
export GIT_COMMIT HOST_UID HOST_GID
DVC ?= uvx --from dvc==3.67.1 dvc

.PHONY: run data dvc-track dvc-pull

run: data

data:
	docker compose --profile data up --build --attach-dependencies data-synthesizer

dvc-track:
	DVC="$(DVC)" ./scripts/dvc_track.sh

dvc-pull:
	$(DVC) pull
