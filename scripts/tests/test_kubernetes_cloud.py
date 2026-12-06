"""Cloud render/identity guards only: no cloud calls or credentials in these tests."""

import importlib.util
import sys
from pathlib import Path

import pytest

FOLDER = Path(__file__).parents[2] / "src/deployment/kubernetes"


def module(name):
    sys.path.insert(0, str(FOLDER))
    try:
        spec = importlib.util.spec_from_file_location("cloud_" + name, FOLDER / (name + ".py"))
        value = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(value)
        return value
    finally:
        sys.path.pop(0)


def test_ingress_exposes_only_frontend_with_tls_and_model_sized_timeout():
    resources = module("public_ingress").resources("https://demo.example", "healthops-ms5-test-ip")
    by_kind = {r["kind"]: r for r in resources}
    assert by_kind["BackendConfig"]["spec"]["timeoutSec"] == 180
    assert by_kind["BackendConfig"]["spec"]["healthCheck"]["requestPath"] == "/health/ready"
    assert by_kind["ManagedCertificate"]["spec"]["domains"] == ["demo.example"]
    assert by_kind["FrontendConfig"]["spec"]["redirectToHttps"]["enabled"]
    rule = by_kind["Ingress"]["spec"]["rules"][0]
    assert rule["host"] == "demo.example"
    assert rule["http"]["paths"][0]["backend"]["service"]["name"] == "web-frontend"
    assert by_kind["Service"]["spec"]["type"] == "ClusterIP"


@pytest.mark.parametrize(
    "origin",
    [
        "http://demo.example",
        "https://user:pass@demo.example",
        "https://demo.example/path",
        "https://demo.example:8443",
        "https://*.example",
    ],
)
def test_ingress_refuses_ambiguous_public_origins(origin):
    with pytest.raises(ValueError):
        module("public_ingress").resources(origin, "healthops-ms5-test-ip")


def test_cloud_bootstrap_is_bound_to_an_explicit_dedicated_cluster():
    cloud = module("deploy_cloud")
    observed = {"metadata": {"uid": "approved-test-uid"}}
    cloud.validate_target(
        "gke_project_us-central1-a_healthops-ms5-test", "approved-test-uid", observed
    )
    with pytest.raises(ValueError, match="dedicated"):
        cloud.validate_target("gke_project_us-central1-a_personal", "approved-test-uid", observed)
    with pytest.raises(ValueError, match="identity"):
        cloud.validate_target("gke_project_us-central1-a_healthops-ms5-test", "wrong", observed)


def test_release_rbac_has_no_secret_or_cluster_mutation_permission():
    resources = module("access").resources("release@synthetic-local.iam.gserviceaccount.com")
    for resource in resources:
        for rule in resource.get("rules", []):
            assert "secrets" not in rule["resources"] and "*" not in rule["resources"]
            assert "*" not in rule["verbs"] and "delete" not in rule["verbs"]
            if resource["kind"] == "ClusterRole":
                assert rule["verbs"] == ["get"]
                assert set(rule["resourceNames"]) == {"healthops-demo", "kube-system"}
