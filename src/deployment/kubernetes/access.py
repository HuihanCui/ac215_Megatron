"""Render bounded release RBAC for an approved Google service account; no cloud calls."""

import argparse
import json
import re

from render import NAMESPACE


def resources(service_account):
    if not re.fullmatch(
        r"[a-z][a-z0-9-]*@[a-z][a-z0-9-]*\.iam\.gserviceaccount\.com", service_account
    ):
        raise ValueError("Expected a Google service account email")
    subject = [{"kind": "User", "apiGroup": "rbac.authorization.k8s.io", "name": service_account}]
    api = "rbac.authorization.k8s.io/v1"
    role = {
        "apiVersion": api,
        "kind": "Role",
        "metadata": {"name": "healthops-release", "namespace": NAMESPACE},
        "rules": [
            {
                "apiGroups": ["apps"],
                "resources": ["deployments"],
                "resourceNames": ["demo-api", "web-frontend"],
                "verbs": ["get", "list", "watch", "patch"],
            },
            {
                "apiGroups": ["batch"],
                "resources": ["jobs"],
                "verbs": ["get", "list", "watch", "create", "patch"],
            },
            {
                "apiGroups": [""],
                "resources": ["configmaps"],
                "resourceNames": ["demo-api-config"],
                "verbs": ["get"],
            },
        ],
    }
    binding = {
        "apiVersion": api,
        "kind": "RoleBinding",
        "metadata": role["metadata"],
        "subjects": subject,
        "roleRef": {
            "apiGroup": "rbac.authorization.k8s.io",
            "kind": "Role",
            "name": "healthops-release",
        },
    }
    identity = {
        "apiVersion": api,
        "kind": "ClusterRole",
        "metadata": {"name": "healthops-release-identity"},
        "rules": [
            {
                "apiGroups": [""],
                "resources": ["namespaces"],
                "resourceNames": [NAMESPACE, "kube-system"],
                "verbs": ["get"],
            }
        ],
    }
    identity_binding = {
        "apiVersion": api,
        "kind": "ClusterRoleBinding",
        "metadata": identity["metadata"],
        "subjects": subject,
        "roleRef": {
            "apiGroup": "rbac.authorization.k8s.io",
            "kind": "ClusterRole",
            "name": "healthops-release-identity",
        },
    }
    return [role, binding, identity, identity_binding]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service-account", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            {"apiVersion": "v1", "kind": "List", "items": resources(args.service_account)}, indent=2
        )
    )


if __name__ == "__main__":
    main()
