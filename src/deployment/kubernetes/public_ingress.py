"""Render GKE HTTPS routing for the synthetic frontend; applying it creates billable resources."""

import argparse
import json
import re
from urllib.parse import urlsplit

from render import metadata, service


def resources(origin, address_name):
    url = urlsplit(origin)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.path not in {"", "/"}
        or url.query
        or url.fragment
        or url.username
        or url.password
        or url.port not in {None, 443}
        or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", url.hostname)
    ):
        raise ValueError("Expected one HTTPS DNS origin")
    if not re.fullmatch(r"healthops-ms5-[a-z0-9-]+", address_name):
        raise ValueError("Use a dedicated healthops-ms5 static address")
    frontend = service("web-frontend", 3000)
    frontend["metadata"]["annotations"] = {
        "cloud.google.com/neg": json.dumps({"ingress": True}),
        "cloud.google.com/backend-config": json.dumps({"ports": {"3000": "showcase-backend"}}),
    }
    backend = {
        "apiVersion": "cloud.google.com/v1",
        "kind": "BackendConfig",
        "metadata": metadata("showcase-backend"),
        "spec": {
            "timeoutSec": 180,
            "connectionDraining": {"drainingTimeoutSec": 180},
            "healthCheck": {
                "type": "HTTP",
                "port": 3000,
                "requestPath": "/health/ready",
                "checkIntervalSec": 5,
                "timeoutSec": 5,
            },
        },
    }
    redirect = {
        "apiVersion": "networking.gke.io/v1beta1",
        "kind": "FrontendConfig",
        "metadata": metadata("showcase-https"),
        "spec": {"redirectToHttps": {"enabled": True, "responseCodeName": "PERMANENT_REDIRECT"}},
    }
    certificate = {
        "apiVersion": "networking.gke.io/v1",
        "kind": "ManagedCertificate",
        "metadata": metadata("showcase-certificate"),
        "spec": {"domains": [url.hostname]},
    }
    ingress = {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "Ingress",
        "metadata": metadata("showcase"),
        "spec": {
            "rules": [
                {
                    "host": url.hostname,
                    "http": {
                        "paths": [
                            {
                                "path": "/",
                                "pathType": "Prefix",
                                "backend": {
                                    "service": {"name": "web-frontend", "port": {"number": 3000}}
                                },
                            }
                        ]
                    },
                }
            ]
        },
    }
    ingress["metadata"]["annotations"] = {
        "kubernetes.io/ingress.class": "gce",
        "kubernetes.io/ingress.global-static-ip-name": address_name,
        "networking.gke.io/managed-certificates": "showcase-certificate",
        "networking.gke.io/v1beta1.FrontendConfig": "showcase-https",
    }
    return [backend, redirect, certificate, frontend, ingress]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--address-name", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            {
                "apiVersion": "v1",
                "kind": "List",
                "items": resources(args.origin, args.address_name),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
