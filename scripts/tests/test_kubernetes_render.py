"""Kubernetes isolation and deployment contracts, without cluster credentials."""

import importlib.util
from pathlib import Path

import pytest

path = Path(__file__).parents[2] / "src/deployment/kubernetes/render.py"
spec = importlib.util.spec_from_file_location("kubernetes_render", path)
kube = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kube)


def render(**changes):
    values = {
        "api_image": "registry.test/healthops/api@sha256:" + "a" * 64,
        "web_image": "registry.test/healthops/web@sha256:" + "b" * 64,
        "model_url": "http://model:11434",
        "writer_model": "synthetic-writer",
    }
    return kube.render(**(values | changes))


@pytest.mark.parametrize("image", ["api:latest", "api@sha256:abc", "api"])
def test_cloud_images_require_content_digests(image):
    with pytest.raises(ValueError, match="immutable"):
        render(api_image=image)
    assert kube.image_reference("healthops-api:local", local=True)


@pytest.mark.parametrize(
    "origin", ["file:///tmp/model", "https://user:secret@host", "http://host/v1", "http://host?q=x"]
)
def test_model_origins_cannot_embed_credentials_or_extra_routes(origin):
    with pytest.raises(ValueError, match="origin"):
        render(model_url=origin)


def test_synthetic_resources_keep_data_private_and_survive_replica_changes():
    phases = render(replicas=3)
    config = next(x for x in phases["storage"] if x["kind"] == "ConfigMap")
    assert config["data"]["HEALTHOPS_DATA_MODE"] == "synthetic"
    assert config["data"]["HEALTHOPS_ASSISTANT_RATE_LIMIT_BACKEND"] == "postgres"
    assert "HEALTHOPS_DATABASE_URL" not in config["data"]
    db = next(x for x in phases["storage"] if x["kind"] == "StatefulSet")
    assert db["spec"]["replicas"] == 1
    assert db["spec"]["volumeClaimTemplates"][0]["spec"]["accessModes"] == ["ReadWriteOnce"]
    for phase in ("api", "web"):
        service, deploy = phases[phase]
        assert service["spec"]["type"] == "ClusterIP"
        assert deploy["spec"]["replicas"] == 3
        pod = deploy["spec"]["template"]["spec"]
        assert not pod["automountServiceAccountToken"]
        assert pod["securityContext"]["runAsNonRoot"]
        assert pod["containers"][0]["securityContext"]["readOnlyRootFilesystem"]
    api = phases["api"][1]["spec"]["template"]["spec"]["containers"][0]
    assert api["livenessProbe"]["httpGet"]["path"] == "/health/live"
    assert api["readinessProbe"]["httpGet"]["path"] == "/health/ready"
    state = phases["web"][1]["spec"]["template"]["spec"]["volumes"][1]
    assert state["secret"] == {"secretName": "demo-state", "defaultMode": 0o440}
    job = phases["migrate"][0]
    assert job["spec"]["backoffLimit"] == 1
    assert job["spec"]["template"]["spec"]["containers"][0]["command"] == [
        "alembic",
        "upgrade",
        "head",
    ]


def test_public_demo_requires_bounded_model_network_and_keeps_api_private():
    with pytest.raises(ValueError, match="egress boundary"):
        render(public_origin="https://demo.example")
    phases = render(
        public_origin="https://demo.example",
        model_url="http://10.10.0.5:11434",
        model_egress_cidr="10.10.0.5/32",
    )
    environment = {
        e["name"]: e["value"]
        for e in phases["web"][1]["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    assert environment["HEALTHOPS_WEB_LOCAL_SESSION"] == "false"
    assert environment["HEALTHOPS_WEB_PUBLIC_ORIGIN"] == "https://demo.example"
    policies = {x["metadata"]["name"]: x["spec"] for x in phases["network"]}
    assert policies["default-deny"]["ingress"] == policies["default-deny"]["egress"] == []
    assert policies["database-boundary"]["egress"] == []
    assert policies["api-boundary"]["ingress"][0]["from"] == [
        {"podSelector": {"matchLabels": {"app": "web-frontend"}}}
    ]
    assert policies["api-boundary"]["egress"][-1] == {
        "to": [{"ipBlock": {"cidr": "10.10.0.5/32"}}],
        "ports": [{"protocol": "TCP", "port": 11434}],
    }
    assert phases["migrate"][0]["spec"]["template"]["metadata"]["labels"]["app"] == "demo-migrate"


@pytest.mark.parametrize("cidr", ["0.0.0.0/0", "10.0.0.0/8", "8.8.8.8/32", "127.0.0.1/32"])
def test_model_egress_cannot_allow_broad_or_public_destinations(cidr):
    with pytest.raises(ValueError, match="private IPv4"):
        render(model_url="http://10.10.0.5:11434", model_egress_cidr=cidr)


def test_model_endpoint_must_match_network_policy():
    with pytest.raises(ValueError, match="match"):
        render(model_url="http://10.10.0.6:11434", model_egress_cidr="10.10.0.5/32")


def test_dns_egress_includes_gke_node_cache_only_on_dns_ports():
    policies = kube.network_policies("10.84.0.10/32", 11434)
    for policy in policies:
        for rule in policy["spec"].get("egress", []):
            if not any(p["port"] == 53 for p in rule.get("ports", [])):
                continue
            assert rule["ports"] == [
                {"protocol": "UDP", "port": 53},
                {"protocol": "TCP", "port": 53},
            ]
            peer = rule["to"][0]
            assert peer["namespaceSelector"]["matchLabels"] == {
                "kubernetes.io/metadata.name": "kube-system"
            }
            assert peer["podSelector"]["matchExpressions"] == [
                {"key": "k8s-app", "operator": "In", "values": ["kube-dns", "node-local-dns"]}
            ]


def test_vertex_deployment_uses_workload_identity_bounded_egress_and_cpu_scaling():
    phases = render(
        backend="vertex",
        vertex_project="example-project",
        model_url=kube.VERTEX_ORIGIN,
        model_name=kube.VERTEX_MODEL,
        writer_model=kube.VERTEX_MODEL,
        public_origin="https://demo.example",
    )
    assert phases["api"][1]["spec"]["template"]["spec"]["serviceAccountName"] == kube.VERTEX_KSA
    config = next(r["data"] for r in phases["storage"] if r["kind"] == "ConfigMap")
    assert "HEALTHOPS_ASSISTANT_THINKING" not in config
    assert config["HEALTHOPS_ASSISTANT_WRITER_MODEL_BACKEND"] == "vertex"
    # Traces leave through the same private Google API VIP as Vertex; no new egress rule.
    assert (config["HEALTHOPS_TRACE_EXPORTER"], config["HEALTHOPS_TRACE_PROJECT"]) == (
        "gcp",
        "example-project",
    )
    assert config["HEALTHOPS_MCP_PUBLIC_URL"] == "https://demo.example"
    (alias,) = phases["api"][1]["spec"]["template"]["spec"]["hostAliases"]
    assert alias["ip"] in kube.GOOGLE_API_VIP.replace("8/30", "8")
    assert alias["hostnames"] == ["aiplatform.googleapis.com", "cloudtrace.googleapis.com"]
    assert any(r["kind"] == "ServiceAccount" for r in phases["storage"])
    policy = next(p for p in phases["network"] if p["metadata"]["name"] == "api-boundary")
    external = {
        (peer["ipBlock"]["cidr"], rule["ports"][0]["port"])
        for rule in policy["spec"]["egress"]
        for peer in rule["to"]
        if "ipBlock" in peer
    }
    assert external == {(kube.GOOGLE_API_VIP, 443), ("169.254.169.254/32", 80)}
    scale = phases["autoscaling"][0]["spec"]
    assert scale["scaleTargetRef"]["name"] == "demo-api"
    assert (scale["minReplicas"], scale["maxReplicas"]) == (2, 4)
