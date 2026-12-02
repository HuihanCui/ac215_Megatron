"""Deploy only to the named local kind cluster and initialize an isolated synthetic account."""

import argparse
import base64
import json
import os
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import urlopen

from render import DATABASE, NAMESPACE, render

ROOT = Path(__file__).resolve().parents[3]
CONTEXT = "kind-healthops-ms5"


class Cluster:
    def __init__(self, executable, kubeconfig, context=CONTEXT):
        self.context = context
        self.command = [
            str(executable),
            "--kubeconfig",
            str(kubeconfig),
            "--context",
            context,
        ]

    def run(self, *args, body=None):
        result = subprocess.run(
            self.command + list(args),
            input=json.dumps(body) if body is not None else None,
            text=True,
            capture_output=True,
        )
        if result.returncode:
            # Kubernetes errors can contain submitted secret values. Keep them off the terminal.
            raise RuntimeError(f"Kubernetes operation failed: {args[0]}")
        return result.stdout

    def get(self, kind, name, namespaced=True):
        args = ["get", kind, name, "--ignore-not-found", "-o", "json"]
        if namespaced:
            args += ["-n", NAMESPACE]
        raw = self.run(*args)
        return json.loads(raw) if raw.strip() else None

    def apply(self, items):
        self.run(
            "apply",
            "-f",
            "-",
            body={"apiVersion": "v1", "kind": "List", "items": items},
        )

    def secret(self, name, values):
        self.apply(
            [
                {
                    "apiVersion": "v1",
                    "kind": "Secret",
                    "type": "Opaque",
                    "metadata": {"name": name, "namespace": NAMESPACE},
                    "stringData": values,
                }
            ]
        )

    def wait(self, kind, name):
        if kind == "job":
            self.run(
                "wait",
                "--for=condition=complete",
                f"job/{name}",
                "-n",
                NAMESPACE,
                "--timeout=150s",
            )
        else:
            self.run("rollout", "status", f"{kind}/{name}", "-n", NAMESPACE, "--timeout=180s")

    @contextmanager
    def forward(self, service, remote_port):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            local_port = sock.getsockname()[1]
        child = subprocess.Popen(
            self.command
            + [
                "port-forward",
                "-n",
                NAMESPACE,
                "service/" + service,
                f"{local_port}:{remote_port}",
                "--address=127.0.0.1",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(100):
                if child.poll() is not None:
                    raise RuntimeError("Local Kubernetes tunnel exited before readiness")
                try:
                    with socket.create_connection(("127.0.0.1", local_port), timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Local Kubernetes tunnel did not become ready")
            yield local_port
        finally:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def secret_values(resource):
    return {
        key: base64.b64decode(value, validate=True).decode()
        for key, value in (resource or {}).get("data", {}).items()
    }


def deploy(args):
    return bootstrap(args)


def bootstrap(args, cluster=None, *, local=True, public_origin=None, model_egress_cidr=None):
    output = args.output.resolve()
    if ".local" not in output.parts:
        raise ValueError("Bootstrap credentials must stay under an ignored .local directory")
    output.mkdir(parents=True, exist_ok=True)
    cluster = cluster or Cluster(args.kubectl, args.kubeconfig)
    current = cluster.get("namespace", NAMESPACE, namespaced=False)
    if (
        current
        and current.get("metadata", {}).get("labels", {}).get("healthops-data-mode") != "synthetic"
    ):
        raise ValueError("Refusing a namespace not explicitly labeled synthetic")
    revision = ("local-" if local else "cloud-") + secrets.token_hex(4)
    phases = render(
        args.api_image,
        args.web_image,
        args.model_url,
        writer_model=args.writer_model,
        model_name=args.model_name,
        backend=args.backend,
        vertex_project=getattr(args, "vertex_project", None),
        revision=revision,
        replicas=args.replicas,
        local=local,
        public_origin=public_origin,
        model_egress_cidr=model_egress_cidr,
    )
    cluster.apply(phases["storage"][:1])
    if "network" in phases:
        cluster.apply(phases["network"])
    database = secret_values(cluster.get("secret", "demo-database"))
    if database:
        if database.get("POSTGRES_DB") != DATABASE or database.get("POSTGRES_USER") != "healthops":
            raise ValueError("Existing database secret has an unexpected identity")
    else:
        database = {
            "POSTGRES_USER": "healthops",
            "POSTGRES_DB": DATABASE,
            "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        }
        cluster.secret("demo-database", database)
    from urllib.parse import quote

    password = quote(database["POSTGRES_PASSWORD"], safe="")
    db_url = f"postgresql+psycopg://healthops:{password}@demo-db:5432/{DATABASE}"
    api_database = secret_values(cluster.get("secret", "demo-api-database"))
    if api_database and api_database.get("HEALTHOPS_DATABASE_URL") != db_url:
        raise ValueError("API and database secrets disagree; preserve both for inspection")
    cluster.secret("demo-api-database", {"HEALTHOPS_DATABASE_URL": db_url})
    cluster.apply(phases["storage"][1:])
    cluster.wait("statefulset", "demo-db")
    cluster.apply(phases["migrate"])
    cluster.wait("job", phases["migrate"][0]["metadata"]["name"])
    cluster.apply(phases["api"])
    cluster.wait("deployment", "demo-api")
    if "autoscaling" in phases:
        cluster.apply(phases["autoscaling"])
    saved = secret_values(cluster.get("secret", "demo-state"))
    for name in ("demo.json", "credentials.json"):
        if name in saved:
            target = output / name
            target.write_text(saved[name])
            target.chmod(0o600)
    with (
        cluster.forward("demo-db", 5432) as db_port,
        cluster.forward("demo-api", 8000) as api_port,
    ):
        environment = dict(os.environ)
        environment.update(
            HEALTHOPS_ENVIRONMENT="local",
            HEALTHOPS_DATA_MODE="synthetic",
            HEALTHOPS_DATABASE_URL=f"postgresql+psycopg://healthops:{password}@127.0.0.1:{db_port}/{DATABASE}",
        )
        command = [
            "uv",
            "run",
            "--locked",
            "python",
            "-m",
            "healthops.web_demo",
            "--api-url",
            f"http://127.0.0.1:{api_port}",
            "--output-dir",
            str(output),
        ]
        subprocess.run(command, cwd=ROOT / "src/api-service", env=environment, check=True)
    cluster.secret(
        "demo-state",
        {name: (output / name).read_text() for name in ("demo.json", "credentials.json")},
    )
    cluster.apply(phases["web"])
    cluster.wait("deployment", "web-frontend")
    with cluster.forward("web-frontend", 3000) as port:
        with urlopen(f"http://127.0.0.1:{port}/demo-config", timeout=5) as response:
            config = json.load(response)
        if not config.get("public_session" if public_origin else "local_session") or not config.get(
            "end_date"
        ):
            raise RuntimeError("Frontend configuration was not initialized")
    report = {
        "context": cluster.context,
        "namespace": NAMESPACE,
        "replicas": args.replicas,
        "revision": revision,
        "observed_at": datetime.now(UTC).isoformat(),
        "bootstrap_verified": True,
        "real_model_answer_verified": False,
    }
    (output.parent / "deployment.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        "Synthetic Kubernetes application ready; real-model question verification remains required."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubectl", type=Path, default=ROOT / ".local/bin/kubectl")
    parser.add_argument("--kubeconfig", type=Path, default=ROOT / ".local/kubernetes/config")
    parser.add_argument("--output", type=Path, default=ROOT / ".local/kubernetes/demo-state")
    parser.add_argument("--api-image", default="healthops-ms5-api:local")
    parser.add_argument("--web-image", default="healthops-ms5-web:local")
    parser.add_argument("--model-url", default="http://host.docker.internal:11434")
    parser.add_argument("--model-name", default="qwen3:8b")
    parser.add_argument("--writer-model", default="healthops-writer-focused16-step32:q4_K_M")
    parser.add_argument("--backend", choices=["ollama", "vllm"], default="ollama")
    parser.add_argument("--replicas", type=int, default=2)
    deploy(parser.parse_args())


if __name__ == "__main__":
    main()
