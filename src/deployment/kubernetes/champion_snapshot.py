"""Read the active synthetic reconciliation identity without reading any Secret."""

import argparse
import json
import re
from pathlib import Path

from model_release import MODEL_SHA, MODEL_URI, bundle_uri
from release import Cluster


def snapshot(cluster, expected_uid, *, local=False):
    if cluster.get("namespace", "kube-system", False)["metadata"]["uid"] != expected_uid:
        raise ValueError("Cluster identity differs from the approved target")
    namespace = cluster.get("namespace", "healthops-demo", False)
    if namespace["metadata"].get("labels", {}).get("healthops-data-mode") != "synthetic":
        raise ValueError("Expected the isolated synthetic namespace")
    template = cluster.get("deployment", "demo-api")["spec"]["template"]
    annotations = template.get("metadata", {}).get("annotations", {})
    sha, uri = annotations.get(MODEL_SHA), annotations.get(MODEL_URI)
    if sha is None and uri is None:
        return {"sha256": "none", "uri": "", "gcs_path": ""}
    if not re.fullmatch(r"[a-f0-9]{64}", sha or "") or not uri:
        raise ValueError("Active model metadata is incomplete")
    location = bundle_uri(uri, local=local)
    return {"sha256": sha, **location}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("kubeconfig", "context", "expected-cluster-uid", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--kubectl", default="kubectl")
    parser.add_argument("--github-output")
    parser.add_argument("--local", action="store_true")
    args = parser.parse_args(argv)
    if not args.expected_cluster_uid:
        raise ValueError("Expected a pinned cluster identity")
    if args.local and args.context != "kind-healthops-ms5":
        raise ValueError("Local snapshots require the dedicated kind context")
    result = snapshot(
        Cluster(args.kubectl, args.kubeconfig, args.context),
        args.expected_cluster_uid,
        local=args.local,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    if args.github_output:
        with Path(args.github_output).open("a") as stream:
            for key, value in result.items():
                stream.write(f"{key}={value}\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
