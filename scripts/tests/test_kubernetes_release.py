"""Release control-flow tests; real local rollout evidence is recorded separately."""

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

folder = Path(__file__).parents[2] / "src/deployment/kubernetes"
sys.path.insert(0, str(folder))
spec = importlib.util.spec_from_file_location("kube_release", folder / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
sys.path.pop(0)


class Cluster:
    timeout = 20

    def __init__(self, fail=None):
        self.images = {"demo-api": "api:old", "web-frontend": "web:old"}
        self.fail = fail
        self.operations = []

    def get(self, kind, name, namespaced=True):
        if kind == "namespace":
            return {
                "metadata": {"uid": "approved-uid", "labels": {"healthops-data-mode": "synthetic"}}
            }
        if kind == "configmap":
            return {
                "data": {
                    "HEALTHOPS_DATA_MODE": "synthetic",
                    "HEALTHOPS_ASSISTANT_RATE_LIMIT_BACKEND": "postgres",
                }
            }
        container = "api" if name == "demo-api" else "web"
        return {
            "spec": {
                "template": {
                    "spec": {
                        "containers": [
                            {
                                "name": container,
                                "image": self.images[name],
                                "envFrom": [{"secretRef": {"name": "demo-api-database"}}],
                            }
                        ]
                    }
                }
            }
        }

    def apply(self, job):
        self.operations.append(("migration", copy.deepcopy(job)))
        if self.fail == "migration":
            raise RuntimeError("migration failed")

    def set_image(self, name, container, image):
        self.operations.append(("image", name, image))
        self.images[name] = image

    def wait(self, kind, name):
        if (
            self.fail == "web"
            and kind == "deployment"
            and name == "web-frontend"
            and self.images[name] == "web:new"
        ):
            raise RuntimeError("bad new image")


def execute(cluster, verify=lambda: {"real_model_verified": True}, **changes):
    args = {
        "expected_uid": "approved-uid",
        "revision": "test-1",
        "api_image": "api:new",
        "web_image": "web:new",
        "verify": verify,
    }
    return release.release(cluster, **(args | changes))


def test_success_requires_migration_and_observed_model_verification():
    cluster = Cluster()
    result = execute(cluster)
    assert result["released"] and result["real_model_verified"]
    assert cluster.operations[0][0] == "migration"
    job = cluster.operations[0][1]
    assert job["spec"]["template"]["metadata"]["labels"]["app"] == "demo-migrate"
    assert job["spec"]["template"]["spec"]["containers"][0]["command"] == [
        "alembic",
        "upgrade",
        "head",
    ]
    assert cluster.images == {"demo-api": "api:new", "web-frontend": "web:new"}


def test_migration_failure_never_changes_running_images():
    cluster = Cluster(fail="migration")
    result = execute(cluster)
    assert not result["released"] and result["phase"] == "migration"
    assert not any(op[0] == "image" for op in cluster.operations)


@pytest.mark.parametrize("failure", ["web", "question"])
def test_failed_rollout_or_model_question_restores_both_previous_images(failure):
    cluster = Cluster(fail=failure)

    def question():
        raise ValueError("model verification failed")

    result = execute(cluster, verify=question)
    assert not result["released"]
    assert result["rollback"] == {
        "restored": ["web-frontend", "demo-api"],
        "failed": [],
        "schema_downgraded": False,
    }
    assert cluster.images == {"demo-api": "api:old", "web-frontend": "web:old"}


def test_wrong_cluster_stops_before_mutation():
    cluster = Cluster()
    with pytest.raises(ValueError, match="identity"):
        execute(cluster, expected_uid="another-cluster")
    assert cluster.operations == []


def test_verification_rejects_redirects_before_sending_credentials():
    handler = release.NoRedirect()
    with pytest.raises(ValueError, match="redirects"):
        handler.redirect_request(None, None, 302, "redirect", {}, "https://other.example")


@pytest.mark.parametrize(
    "origin,local",
    [
        ("http://cloud.example", False),
        ("https://user:password@demo.example", False),
        ("http://cloud.example", True),
    ],
)
def test_verification_origins_fail_closed_before_network(origin, local):
    with pytest.raises(ValueError):
        release.verify_question(origin, "writer", local=local)


class ModelCluster(Cluster):
    def __init__(self):
        super().__init__()
        self.templates = {
            name: super(ModelCluster, self).get("deployment", name)["spec"]["template"]
            for name in self.images
        }

    def get(self, kind, name, namespaced=True):
        if kind == "deployment":
            template = copy.deepcopy(self.templates[name])
            template["spec"]["containers"][0]["image"] = self.images[name]
            return {"spec": {"template": template}}
        return super().get(kind, name, namespaced)

    def set_template(self, name, template, *, expected):
        if self.get("deployment", name)["spec"]["template"] != expected:
            raise RuntimeError("Concurrent template change")
        self.templates[name] = copy.deepcopy(template)
        self.images[name] = template["spec"]["containers"][0]["image"]
        self.operations.append(("template", name))


MODEL = {
    "version": "synthetic-fixture-model",
    "sha256": "b" * 64,
    "uri": "gs://fixture/pipelines/runs/ms5-1/promotion",
    "data_version": "synthetic-fixture",
}
IMAGE = "registry.test/api@sha256:" + "c" * 64


def model_verified():
    return {"real_model_verified": True, "reconciliation_artifact_sha256": MODEL["sha256"]}


def test_model_release_preserves_weights_across_later_code_release():
    cluster = ModelCluster()
    result = execute(
        cluster, model_verified, api_image=IMAGE, candidate=MODEL, expected_champion="none"
    )
    assert result["released"]
    template = cluster.get("deployment", "demo-api")["spec"]["template"]
    assert template["metadata"]["annotations"]["healthops-model-sha256"] == MODEL["sha256"]
    pod = template["spec"]
    assert pod["initContainers"][0]["image"] == IMAGE
    assert pod["containers"][0]["volumeMounts"][-1]["readOnly"] is True
    assert pod["containers"][0]["env"][-1]["value"] == "/models/reconcile"
    # A routine code release updates the API container but retains the accepted init image.
    assert execute(cluster, model_verified, api_image="api:next")["released"]
    pod = cluster.get("deployment", "demo-api")["spec"]["template"]["spec"]
    assert pod["containers"][0]["image"] == "api:next"
    assert pod["initContainers"][0]["image"] == IMAGE


def test_changed_champion_stops_promotion_before_migration():
    cluster = ModelCluster()
    with pytest.raises(ValueError, match="champion changed"):
        execute(
            cluster, model_verified, api_image=IMAGE, candidate=MODEL, expected_champion="a" * 64
        )
    assert cluster.operations == []


def test_incorrect_served_model_rolls_back_template_and_images():
    cluster = ModelCluster()
    previous = copy.deepcopy(cluster.templates["demo-api"])
    result = execute(
        cluster,
        lambda: {"real_model_verified": True, "reconciliation_artifact_sha256": "d" * 64},
        api_image=IMAGE,
        candidate=MODEL,
        expected_champion="none",
    )
    assert not result["released"] and not result["rollback"]["failed"]
    assert cluster.get("deployment", "demo-api")["spec"]["template"] == previous
    assert cluster.images == {"demo-api": "api:old", "web-frontend": "web:old"}


def test_code_release_cannot_silently_drop_reconciliation_verification():
    cluster = ModelCluster()
    assert execute(
        cluster, model_verified, api_image=IMAGE, candidate=MODEL, expected_champion="none"
    )["released"]
    result = execute(cluster, lambda: {"real_model_verified": True}, api_image="api:next")
    assert not result["released"]
    assert cluster.images["demo-api"] == IMAGE
    assert cluster.templates["demo-api"]["spec"]["initContainers"][0]["image"] == IMAGE


def test_model_rollback_does_not_overwrite_a_concurrent_operator_template_change():
    cluster = ModelCluster()

    def changed_during_verification():
        cluster.templates["demo-api"]["metadata"]["annotations"]["operator-change"] = "preserve"
        raise RuntimeError("Verification failed after an independent operator change")

    result = execute(
        cluster,
        changed_during_verification,
        api_image=IMAGE,
        candidate=MODEL,
        expected_champion="none",
    )
    assert not result["released"]
    assert result["rollback"]["failed"] == ["demo-api"]
    assert result["rollback"]["restored"] == ["web-frontend"]
    assert cluster.templates["demo-api"]["metadata"]["annotations"]["operator-change"] == "preserve"
    assert cluster.images["web-frontend"] == "web:old"
