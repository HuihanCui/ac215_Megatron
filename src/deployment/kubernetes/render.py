"""Render isolated synthetic Kubernetes resources; never contact a cluster or cloud."""

import argparse
import json
import re
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

NAMESPACE = "healthops-demo"
DATABASE = "healthops_web_demo"
VERTEX_ORIGIN = "https://aiplatform.googleapis.com"
VERTEX_MODEL = "google/gemini-3.5-flash-lite"
VERTEX_KSA = "vertex-api"
GOOGLE_API_VIP = "199.36.153.8/30"


def image_reference(value, local):
    if local and re.fullmatch(r"[a-z0-9./_-]+:[A-Za-z0-9._-]+", value):
        return value
    if not re.fullmatch(r"[a-z0-9./:_-]+@sha256:[a-f0-9]{64}", value):
        raise ValueError("Deployment images must use immutable sha256 references")
    return value


def metadata(name, component=None):
    result = {"name": name, "namespace": NAMESPACE}
    if component:
        result["labels"] = {"app": component, "app.kubernetes.io/part-of": "healthops"}
    return result


def service(name, port):
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": metadata(name, name),
        "spec": {
            "type": "ClusterIP",
            "selector": {"app": name},
            "ports": [{"name": "http" if port != 5432 else "postgres", "port": port}],
        },
    }


def container_security():
    return {
        "allowPrivilegeEscalation": False,
        "readOnlyRootFilesystem": True,
        "capabilities": {"drop": ["ALL"]},
    }


def pod_spec(containers, uid=10001, volumes=None):
    return {
        "automountServiceAccountToken": False,
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": uid,
            "runAsGroup": uid,
            "fsGroup": uid,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "containers": containers,
        "volumes": volumes or [{"name": "tmp", "emptyDir": {}}],
    }


def app_container(name, image, port):
    return {
        "name": name,
        "image": image,
        "imagePullPolicy": "IfNotPresent",
        "ports": [{"containerPort": port}],
        "securityContext": container_security(),
        "resources": {
            "requests": {"cpu": "100m", "memory": "128Mi"},
            "limits": {"cpu": "1", "memory": "768Mi"},
        },
        "readinessProbe": {
            "httpGet": {"path": "/health/ready", "port": port},
            "periodSeconds": 5,
        },
        "livenessProbe": {
            "httpGet": {"path": "/health/ready", "port": port},
            "periodSeconds": 15,
            "failureThreshold": 4,
        },
        "startupProbe": {
            "httpGet": {"path": "/health/ready", "port": port},
            "periodSeconds": 3,
            "failureThreshold": 40,
        },
        "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
    }


def deployment(name, container, replicas, volumes=None):
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": metadata(name, name),
        "spec": {
            "replicas": replicas,
            "revisionHistoryLimit": 3,
            "progressDeadlineSeconds": 180,
            "strategy": {"rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0}},
            "selector": {"matchLabels": {"app": name}},
            "template": {
                "metadata": {"labels": {"app": name}},
                "spec": pod_spec([container], volumes=volumes),
            },
        },
    }


def network_policies(model_cidr, model_port, *, vertex=False):
    """Deny by default; expose only the frontend and explicit service dependencies.

    Enforcement requires a NetworkPolicy-capable CNI, such as GKE Dataplane V2.
    A manifest accepted by kind's default CNI does not prove packet filtering.
    """
    destination = ip_network(model_cidr, strict=True)
    if not vertex and (
        destination.version != 4
        or destination.prefixlen != 32
        or not any(
            destination.subnet_of(ip_network(block))
            for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        )
    ):
        raise ValueError("Model egress must identify one private IPv4 address (/32)")

    def peer(app):
        return {"podSelector": {"matchLabels": {"app": app}}}

    def policy(name, selector, **rules):
        return {
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": metadata(name),
            "spec": {
                "podSelector": selector,
                "policyTypes": ["Ingress", "Egress"],
                **rules,
            },
        }

    def ports(port):
        return [{"protocol": "TCP", "port": port}]

    dns = {
        "to": [
            {
                "namespaceSelector": {
                    "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
                },
                "podSelector": {
                    "matchExpressions": [
                        {
                            "key": "k8s-app",
                            "operator": "In",
                            "values": ["kube-dns", "node-local-dns"],
                        }
                    ]
                },
            }
        ],
        "ports": [{"protocol": proto, "port": 53} for proto in ("UDP", "TCP")],
    }

    def selected(app):
        return {"matchLabels": {"app": app}}

    def ip_rule(cidr, port):
        return {"to": [{"ipBlock": {"cidr": cidr}}], "ports": ports(port)}

    model_rules = (
        [ip_rule(GOOGLE_API_VIP, 443), ip_rule("169.254.169.254/32", 80)]
        if vertex
        else [ip_rule(str(destination), model_port)]
    )
    return [
        policy("default-deny", {}, ingress=[], egress=[]),
        policy(
            "frontend-boundary",
            selected("web-frontend"),
            ingress=[{"ports": ports(3000)}],
            egress=[dns, {"to": [peer("demo-api")], "ports": ports(8000)}],
        ),
        policy(
            "api-boundary",
            selected("demo-api"),
            ingress=[{"from": [peer("web-frontend")], "ports": ports(8000)}],
            egress=[
                dns,
                {"to": [peer("demo-db")], "ports": ports(5432)},
                *model_rules,
            ],
        ),
        policy(
            "database-boundary",
            selected("demo-db"),
            ingress=[{"from": [peer("demo-api"), peer("demo-migrate")], "ports": ports(5432)}],
            egress=[],
        ),
        policy(
            "migration-boundary",
            selected("demo-migrate"),
            ingress=[],
            egress=[dns, {"to": [peer("demo-db")], "ports": ports(5432)}],
        ),
    ]


def render(
    api_image,
    web_image,
    model_url,
    *,
    writer_model,
    model_name="qwen3:8b",
    backend="ollama",
    revision="local",
    replicas=2,
    local=False,
    public_origin=None,
    model_egress_cidr=None,
    vertex_project=None,
):
    api_image, web_image = (image_reference(v, local) for v in (api_image, web_image))
    url = urlsplit(model_url)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username
        or url.password
        or url.path not in {"", "/"}
        or url.query
        or url.fragment
    ):
        raise ValueError("Model endpoint must be a fixed HTTP origin without credentials")
    if backend not in {"ollama", "vllm", "vertex"} or not 1 <= replicas <= 4:
        raise ValueError("Unsupported backend or replica count")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", revision):
        raise ValueError("Expected a short DNS-safe release identifier")
    if backend == "vertex":
        if not vertex_project or not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", vertex_project):
            raise ValueError("Vertex requires a GCP project ID")
        if model_url != VERTEX_ORIGIN or model_egress_cidr:
            raise ValueError("Global Vertex uses the Google private API VIP")
        if not all(name.startswith("google/gemini-") for name in (model_name, writer_model)):
            raise ValueError("Both Vertex models must be Gemini models")
    if public_origin:
        origin = urlsplit(public_origin)
        if (
            origin.scheme != "https"
            or not origin.hostname
            or origin.username
            or origin.password
            or origin.path not in {"", "/"}
            or origin.query
            or origin.fragment
            or origin.port not in {None, 443}
            or origin.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("Public demo requires a fixed HTTPS origin")
        if not model_egress_cidr and backend != "vertex":
            raise ValueError("Public demo requires an explicit model egress boundary")
        public_origin = public_origin.rstrip("/")
    policies = []
    if backend == "vertex":
        policies = network_policies(GOOGLE_API_VIP, 443, vertex=True)
    elif model_egress_cidr:
        policies = network_policies(
            model_egress_cidr, url.port or (443 if url.scheme == "https" else 80)
        )
        if ip_address(url.hostname) not in ip_network(model_egress_cidr):
            raise ValueError("Model endpoint must match the explicit egress address")
    namespace = {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": NAMESPACE,
            "labels": {
                "healthops-data-mode": "synthetic",
                "pod-security.kubernetes.io/enforce": "restricted",
            },
        },
    }
    config = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": metadata("demo-api-config"),
        "data": {
            "HEALTHOPS_ENVIRONMENT": "local",
            "HEALTHOPS_ASSISTANT_RATE_LIMIT_BACKEND": "postgres",
            "HEALTHOPS_DATA_MODE": "synthetic",
            "HEALTHOPS_DEMO_ROLLING_DATES": "true",
            "HEALTHOPS_ASSISTANT_MODEL_BASE_URL": model_url,
            "HEALTHOPS_ASSISTANT_MODEL_BACKEND": backend,
            "HEALTHOPS_ASSISTANT_MODEL_NAME": model_name,
            "HEALTHOPS_ASSISTANT_WRITER_MODEL_NAME": writer_model,
            **({"HEALTHOPS_ASSISTANT_THINKING": "false"} if backend == "ollama" else {}),
            "HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED": "true",
        },
    }
    db = {
        "name": "postgres",
        "image": "pgvector/pgvector:pg17",
        "ports": [{"containerPort": 5432}],
        "securityContext": container_security(),
        "env": [{"name": "PGDATA", "value": "/var/lib/postgresql/data/pgdata"}],
        "envFrom": [{"secretRef": {"name": "demo-database"}}],
        "resources": {
            "requests": {"cpu": "100m", "memory": "128Mi"},
            "limits": {"cpu": "1", "memory": "512Mi"},
        },
        "readinessProbe": {
            "exec": {"command": ["pg_isready", "-U", "healthops", "-d", DATABASE]},
            "periodSeconds": 3,
        },
        "volumeMounts": [
            {"name": "data", "mountPath": "/var/lib/postgresql/data"},
            {"name": "run", "mountPath": "/var/run/postgresql"},
            {"name": "tmp", "mountPath": "/tmp"},
        ],
    }
    stateful = {
        "apiVersion": "apps/v1",
        "kind": "StatefulSet",
        "metadata": metadata("demo-db", "demo-db"),
        "spec": {
            "serviceName": "demo-db",
            "replicas": 1,
            "selector": {"matchLabels": {"app": "demo-db"}},
            "template": {
                "metadata": {"labels": {"app": "demo-db"}},
                "spec": pod_spec(
                    [db],
                    uid=999,
                    volumes=[
                        {"name": "run", "emptyDir": {}},
                        {"name": "tmp", "emptyDir": {}},
                    ],
                ),
            },
            "volumeClaimTemplates": [
                {
                    "metadata": {"name": "data"},
                    "spec": {
                        "accessModes": ["ReadWriteOnce"],
                        "resources": {"requests": {"storage": "10Gi"}},
                    },
                }
            ],
        },
    }
    api = app_container("api", api_image, 8000)
    api["livenessProbe"]["httpGet"]["path"] = "/health/live"
    api["envFrom"] = [
        {"configMapRef": {"name": "demo-api-config"}},
        {"secretRef": {"name": "demo-api-database"}},
    ]
    migration = {
        "name": "migrate",
        "image": api_image,
        "command": ["alembic", "upgrade", "head"],
        "envFrom": api["envFrom"],
        "securityContext": container_security(),
        "resources": api["resources"],
        "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
    }
    migration_pod = pod_spec([migration])
    migration_pod["restartPolicy"] = "Never"
    job = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": metadata("demo-migrate-" + revision),
        "spec": {
            "backoffLimit": 1,
            "activeDeadlineSeconds": 120,
            "template": {
                "metadata": {"labels": {"app": "demo-migrate"}},
                "spec": migration_pod,
            },
        },
    }
    web = app_container("web", web_image, 3000)
    web["env"] = [
        {"name": "HEALTHOPS_WEB_API_URL", "value": "http://demo-api:8000"},
        {"name": "HEALTHOPS_WEB_DEMO_CONFIG", "value": "/demo-state/demo.json"},
        {
            "name": "HEALTHOPS_WEB_LOCAL_SESSION",
            "value": "false" if public_origin else "true",
        },
        {"name": "HEALTHOPS_WEB_PUBLIC_ORIGIN", "value": public_origin or ""},
    ]
    web["volumeMounts"].append({"name": "demo-state", "mountPath": "/demo-state", "readOnly": True})
    phases = {
        "storage": [namespace, config, service("demo-db", 5432), stateful],
        "migrate": [job],
        "api": [service("demo-api", 8000), deployment("demo-api", api, replicas)],
        "web": [
            service("web-frontend", 3000),
            deployment(
                "web-frontend",
                web,
                replicas,
                volumes=[
                    {"name": "tmp", "emptyDir": {}},
                    {
                        "name": "demo-state",
                        "secret": {"secretName": "demo-state", "defaultMode": 0o440},
                    },
                ],
            ),
        ],
    }
    if backend == "vertex":
        config["data"].update(
            HEALTHOPS_VERTEX_PROJECT=vertex_project,
            HEALTHOPS_VERTEX_LOCATION="global",
            HEALTHOPS_ASSISTANT_WRITER_MODEL_BACKEND="vertex",
            # Request timings (no content) go to Cloud Trace with the same workload identity.
            HEALTHOPS_TRACE_EXPORTER="gcp",
            HEALTHOPS_TRACE_PROJECT=vertex_project,
        )
    if public_origin:
        # The gateway forwards /mcp and the OAuth endpoints; hosted agents such as ChatGPT
        # discover the authorization server at this origin (healthops.mcp_oauth).
        config["data"]["HEALTHOPS_MCP_PUBLIC_URL"] = public_origin
        phases["storage"].append(
            {
                "apiVersion": "v1",
                "kind": "ServiceAccount",
                "metadata": metadata(VERTEX_KSA),
            }
        )
        api_pod = phases["api"][1]["spec"]["template"]["spec"]
        api_pod["serviceAccountName"] = VERTEX_KSA
        # Both APIs are served by the private Google API VIP that the network policy allows.
        api_pod["hostAliases"] = [
            {
                "ip": "199.36.153.8",
                "hostnames": ["aiplatform.googleapis.com", "cloudtrace.googleapis.com"],
            }
        ]
        phases["autoscaling"] = [
            {
                "apiVersion": "autoscaling/v2",
                "kind": "HorizontalPodAutoscaler",
                "metadata": metadata("demo-api"),
                "spec": {
                    "scaleTargetRef": {
                        "apiVersion": "apps/v1",
                        "kind": "Deployment",
                        "name": "demo-api",
                    },
                    "minReplicas": replicas,
                    "maxReplicas": 4,
                    "metrics": [
                        {
                            "type": "Resource",
                            "resource": {
                                "name": "cpu",
                                "target": {
                                    "type": "Utilization",
                                    "averageUtilization": 65,
                                },
                            },
                        }
                    ],
                },
            }
        ]
    if policies:
        phases["network"] = policies
    return phases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("api-image", "web-image", "model-url", "writer-model"):
        parser.add_argument("--" + option, required=True)
    parser.add_argument("--public-origin")
    parser.add_argument("--vertex-project")
    parser.add_argument("--model-egress-cidr")
    parser.add_argument("--model-name", default="qwen3:8b")
    parser.add_argument("--backend", choices=["ollama", "vllm", "vertex"], default="ollama")
    parser.add_argument("--revision", default="local")
    parser.add_argument("--replicas", type=int, default=2)
    parser.add_argument("--local", action="store_true", help="Allow local image tags for kind")
    parser.add_argument(
        "--phase",
        choices=["all", "storage", "migrate", "api", "web", "network", "autoscaling"],
        default="all",
    )
    args = vars(parser.parse_args())
    phase = args.pop("phase")
    resources = render(**args)
    items = [
        item for group, items in resources.items() if phase in {"all", group} for item in items
    ]
    print(json.dumps({"apiVersion": "v1", "kind": "List", "items": items}, indent=2))


if __name__ == "__main__":
    main()
