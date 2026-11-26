"""Initialize an explicitly approved, dedicated GKE showcase cluster using synthetic data.

No resource provisioning, image publication, public routing or IAM changes. This bootstrap
creates namespace-local database/account secrets; run only after approval of the cloud plan.
"""

import argparse
import re
from pathlib import Path

from deploy_local import ROOT, Cluster, bootstrap


def validate_target(context, expected_uid, observed):
    if not re.fullmatch(r"gke_[a-z0-9-]+_[a-z0-9-]+_healthops-ms5-[a-z0-9-]+", context):
        raise ValueError("Expected a dedicated healthops-ms5 GKE context")
    if not expected_uid or observed.get("metadata", {}).get("uid") != expected_uid:
        raise ValueError("Cluster identity differs from the approved target")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "context",
        "expected-cluster-uid",
        "api-image",
        "web-image",
        "model-url",
        "writer-model",
        "public-origin",
        "model-egress-cidr",
    ):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--kubectl", type=Path, default=Path("kubectl"))
    parser.add_argument("--kubeconfig", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / ".local/kubernetes-cloud/demo-state")
    parser.add_argument("--model-name", default="qwen3:8b")
    parser.add_argument("--backend", choices=["ollama", "vllm"], default="ollama")
    parser.add_argument("--replicas", type=int, default=2)
    args = parser.parse_args(argv)
    cluster = Cluster(args.kubectl, args.kubeconfig, args.context)
    observed = cluster.get("namespace", "kube-system", namespaced=False)
    validate_target(args.context, args.expected_cluster_uid, observed)
    return bootstrap(
        args,
        cluster,
        local=False,
        public_origin=args.public_origin,
        model_egress_cidr=args.model_egress_cidr,
    )


if __name__ == "__main__":
    main()
