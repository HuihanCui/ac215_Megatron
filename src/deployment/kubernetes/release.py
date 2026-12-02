"""Release verified images into an initialized synthetic namespace, rolling back on failure.

No provisioning or secret mutation. Database migrations are additive and never rolled back.
Always pin the expected cluster UID; local tags are allowed only on the named kind cluster.
"""

import argparse
import copy
import json
import re
import subprocess
import time
from datetime import date, timedelta
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from deploy_local import Cluster as LocalCluster
from model_release import (
    MODEL_SHA,
    MODEL_VERSION,
    champion,
    template_with_candidate,
    verified_candidate,
)
from render import NAMESPACE, image_reference


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Verification redirects are not permitted")


class Cluster:
    def __init__(self, executable, kubeconfig, context, timeout=180):
        self.command = [str(executable), "--kubeconfig", str(kubeconfig), "--context", context]
        self.timeout = timeout

    def run(self, *args, body=None):
        completed = subprocess.run(
            self.command + list(args),
            input=json.dumps(body) if body is not None else None,
            capture_output=True,
            text=True,
        )
        if completed.returncode:
            raise RuntimeError(f"Kubernetes {args[0]} failed")
        return completed.stdout

    def get(self, kind, name, namespaced=True):
        args = ["get", kind, name, "-o", "json"]
        if namespaced:
            args += ["-n", NAMESPACE]
        return json.loads(self.run(*args))

    def apply(self, resource):
        self.run("apply", "-f", "-", body=resource)

    def set_image(self, name, container, image):
        self.run("set", "image", "deployment/" + name, f"{container}={image}", "-n", NAMESPACE)

    def set_template(self, name, template, *, expected):
        # Compare only the Pod template: status/replica updates do not create false conflicts.
        self.run(
            "patch",
            "deployment/" + name,
            "-n",
            NAMESPACE,
            "--type=json",
            "-p",
            json.dumps(
                [
                    {"op": "test", "path": "/spec/template", "value": expected},
                    {"op": "replace", "path": "/spec/template", "value": template},
                ]
            ),
        )

    def wait(self, kind, name):
        if kind == "job":
            self.run(
                "wait",
                "--for=condition=complete",
                "job/" + name,
                "-n",
                NAMESPACE,
                f"--timeout={self.timeout}s",
            )
        else:
            self.run(
                "rollout",
                "status",
                "deployment/" + name,
                "-n",
                NAMESPACE,
                f"--timeout={self.timeout}s",
            )


def verify_question(origin, writer_model, *, local=False, reconciliation=None):
    """One observed synthetic question through the real gateway; never record bearer tokens."""
    url = urlsplit(origin)
    if url.username or url.password or url.query or url.fragment or url.path not in {"", "/"}:
        raise ValueError("Verification requires a fixed gateway origin")
    if local:
        if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1"}:
            raise ValueError("Local verification must use a loopback HTTP origin")
    elif url.scheme != "https" or not url.hostname:
        raise ValueError("Cloud verification requires HTTPS")
    origin = origin.rstrip("/")

    opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPCookieProcessor(CookieJar()))

    def call(path, body=None, headers=None):
        request = Request(
            origin + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", "Origin": origin, **(headers or {})},
        )
        with opener.open(request, timeout=150) as response:
            return json.load(response)

    config = call("/demo-config")
    # A ready replacement API can briefly race a gateway's old pooled connection.
    # Retry only this read-only identity handshake, never a model request or an auth denial.
    for attempt in range(4):
        try:
            token = call("/demo-session", {}, {"X-HealthOps-Demo": "connect"})["token"]
            break
        except HTTPError as exc:
            exc.close()
            if exc.code != 503 or attempt == 3:
                raise
            time.sleep(attempt + 1)
    headers = {"Authorization": f"Bearer {token}"}
    identity = call("/api/v1/me", headers=headers)
    if identity.get("data_mode") != "synthetic":
        raise ValueError("Refusing model verification outside the synthetic environment")
    end = date.fromisoformat(config["end_date"])
    model_evidence = {}
    if reconciliation:
        result = call(
            "/api/v1/tools/reconcile?"
            + urlencode(
                {
                    "metric": "resting_heart_rate",
                    "date": end.isoformat(),
                    "timezone": config["timezone"],
                }
            ),
            headers=headers,
        )
        if (
            result.get("artifact_sha256") != reconciliation["sha256"]
            or result.get("model_version") != reconciliation["version"]
            or result.get("q50") is None
        ):
            raise ValueError("Serving reconciliation artifact differs from the accepted candidate")
        model_evidence = {"reconciliation_artifact_sha256": result["artifact_sha256"]}
    start = end - timedelta(days=6)
    started = time.perf_counter()
    answer = call(
        "/api/v1/assistant/ask",
        {
            "question": f"How did my resting heart rate change from {start} to {end}?",
            "timezone": config["timezone"],
        },
        headers,
    )
    if writer_model.startswith("google/gemini-"):
        verified_model = any(
            span.get("model") == writer_model
            and span.get("outcome") == "ok"
            and (span.get("completion_tokens") or 0) > 0
            for span in (answer.get("timing") or {}).get("spans", [])
        )
    else:
        verified_model = (
            answer.get("narrative_status") == "generated"
            and (answer.get("narrative_model") or {}).get("name") == writer_model
        )
    if not (
        answer.get("status") == "answered"
        and answer.get("completion_status") == "complete"
        and answer.get("cards")
        and verified_model
    ):
        raise ValueError(
            "Expected a complete answer with evidence cards and a successful model call"
        )
    return {
        **model_evidence,
        "real_model_verified": True,
        "question_seconds": round(time.perf_counter() - started, 3),
        "cards": len(answer["cards"]),
        "writer_model": writer_model,
    }


def verify_application(
    cluster, origin, writer_model, *, local=False, forward=False, reconciliation=None
):
    """Open a fresh kind tunnel after rollout; existing port-forwards are tied to old Pods."""
    if forward:
        if not local:
            raise ValueError("Ephemeral verification tunnels are restricted to local releases")
        tunnel = LocalCluster(cluster.command[0], cluster.command[2], cluster.command[4])
        with tunnel.forward("web-frontend", 3000) as port:
            return verify_question(
                f"http://127.0.0.1:{port}", writer_model, local=True, reconciliation=reconciliation
            )
    return verify_question(origin, writer_model, local=local, reconciliation=reconciliation)


def release(
    cluster,
    *,
    expected_uid,
    revision,
    api_image,
    web_image,
    verify,
    candidate=None,
    expected_champion=None,
):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", revision):
        raise ValueError("Expected a short DNS-safe release revision")
    if (
        not expected_uid
        or cluster.get("namespace", "kube-system", False)["metadata"]["uid"] != expected_uid
    ):
        raise ValueError("Cluster identity does not match the approved target")
    namespace = cluster.get("namespace", NAMESPACE, False)
    if namespace["metadata"].get("labels", {}).get("healthops-data-mode") != "synthetic":
        raise ValueError("Refusing release outside the isolated synthetic namespace")
    config = cluster.get("configmap", "demo-api-config")["data"]
    if (
        config.get("HEALTHOPS_DATA_MODE") != "synthetic"
        or config.get("HEALTHOPS_ASSISTANT_RATE_LIMIT_BACKEND") != "postgres"
    ):
        raise ValueError("Synthetic mode and shared admission must be configured before release")
    names = {"demo-api": ("api", api_image), "web-frontend": ("web", web_image)}
    previous = {}
    for name, (container_name, _) in names.items():
        deployment = cluster.get("deployment", name)
        containers = deployment["spec"]["template"]["spec"]["containers"]
        previous[name] = next(c["image"] for c in containers if c["name"] == container_name)
        if name == "demo-api":
            previous_template = copy.deepcopy(deployment["spec"]["template"])
            api_pod = copy.deepcopy(deployment["spec"]["template"]["spec"])
    candidate_template = None
    if candidate:
        if expected_champion is None or champion(previous_template) != expected_champion:
            raise ValueError("The active champion changed; re-evaluate before promotion")
        candidate_template = template_with_candidate(previous_template, api_image, candidate)
    # Reuse established environment and database references without reading any Secret.
    migration = next(c for c in api_pod["containers"] if c["name"] == "api")
    migration.update(name="migrate", image=api_image, command=["alembic", "upgrade", "head"])
    for key in ("ports", "readinessProbe", "livenessProbe", "startupProbe"):
        migration.pop(key, None)
    api_pod["containers"] = [migration]
    api_pod.pop("initContainers", None)
    api_pod["restartPolicy"] = "Never"
    job_name = "demo-release-" + revision
    job = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": job_name, "namespace": NAMESPACE},
        "spec": {
            "backoffLimit": 0,
            "activeDeadlineSeconds": cluster.timeout,
            "template": {"metadata": {"labels": {"app": "demo-migrate"}}, "spec": api_pod},
        },
    }
    report = {
        "revision": revision,
        "released": False,
        "previous_images": previous,
        "rollback": None,
    }
    # Failed migrations cannot safely downgrade a schema. Stop before mutating Deployments.
    try:
        cluster.apply(job)
        cluster.wait("job", job_name)
    except Exception as exc:
        report.update(failure=type(exc).__name__, phase="migration")
        return report
    changed = []
    try:
        for name, (container, image) in names.items():
            changed.append(name)  # Even a timed-out patch may have reached the API server.
            if name == "demo-api" and candidate_template:
                cluster.set_template(name, candidate_template, expected=previous_template)
                candidate_template = cluster.get("deployment", name)["spec"]["template"]
            else:
                cluster.set_image(name, container, image)
            cluster.wait("deployment", name)
        evidence = verify()
        if evidence.get("real_model_verified") is not True:
            raise ValueError("Release requires observed model verification")
        expected_model = candidate["sha256"] if candidate else champion(previous_template)
        if (
            expected_model != "none"
            and evidence.get("reconciliation_artifact_sha256") != expected_model
        ):
            raise ValueError("Release requires the expected reconciliation artifact to be served")
        report.update(evidence)
        report["released"] = True
    except Exception as exc:
        restored, failures = [], []
        for name in reversed(changed):
            try:
                if name == "demo-api" and candidate_template:
                    current = cluster.get("deployment", name)["spec"]["template"]
                    if current != previous_template:
                        cluster.set_template(name, previous_template, expected=candidate_template)
                else:
                    cluster.set_image(name, names[name][0], previous[name])
                cluster.wait("deployment", name)
                restored.append(name)
            except Exception:
                failures.append(name)
        report["failure"] = type(exc).__name__
        report["rollback"] = {"restored": restored, "failed": failures, "schema_downgraded": False}
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "context",
        "expected-cluster-uid",
        "revision",
        "api-image",
        "web-image",
        "verify-url",
        "writer-model",
    ):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--kubectl", default="kubectl")
    parser.add_argument("--kubeconfig", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--local-forward", action="store_true")
    for name in (
        "candidate-bundle",
        "candidate-commit",
        "candidate-data-version",
        "candidate-uri",
        "expected-champion",
    ):
        parser.add_argument("--" + name)
    args = parser.parse_args(argv)
    if args.local_forward and not args.local:
        raise ValueError("Local verification tunnels require --local")
    candidate_fields = (
        args.candidate_bundle,
        args.candidate_commit,
        args.candidate_data_version,
        args.candidate_uri,
        args.expected_champion,
    )
    if any(candidate_fields) and not all(candidate_fields):
        raise ValueError(
            "Candidate release requires bundle, source, data, URI and expected champion"
        )
    candidate = (
        verified_candidate(
            args.candidate_bundle,
            commit=args.candidate_commit,
            data_version=args.candidate_data_version,
            uri=args.candidate_uri,
            local=args.local,
        )
        if args.candidate_bundle
        else None
    )
    if (args.local and args.context != "kind-healthops-ms5") or (
        not args.local and not args.context.startswith("gke_")
    ):
        raise ValueError("Unexpected release context")
    images = [image_reference(value, args.local) for value in (args.api_image, args.web_image)]
    cluster = Cluster(args.kubectl, args.kubeconfig, args.context, args.timeout)

    def verify():
        expected = candidate
        if not expected:
            annotations = (
                cluster.get("deployment", "demo-api")["spec"]["template"]
                .get("metadata", {})
                .get("annotations", {})
            )
            if MODEL_SHA in annotations:
                expected = {"sha256": annotations[MODEL_SHA], "version": annotations[MODEL_VERSION]}
        return verify_application(
            cluster,
            args.verify_url,
            args.writer_model,
            local=args.local,
            forward=args.local_forward,
            reconciliation=expected,
        )

    result = release(
        cluster,
        expected_uid=args.expected_cluster_uid,
        revision=args.revision,
        api_image=images[0],
        web_image=images[1],
        verify=verify,
        candidate=candidate,
        expected_champion=args.expected_champion,
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"released": result["released"], "rollback": result["rollback"]}))
    return 0 if result["released"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
