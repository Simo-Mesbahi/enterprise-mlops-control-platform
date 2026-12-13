"""Verify an isolated Docker or Kubernetes serving endpoint against release evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import urllib.error
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--url")
    parser.add_argument("--principals", type=Path)
    parser.add_argument("--token-file", type=Path, required=True)
    arguments = parser.parse_args()
    if arguments.principals:
        token = secrets.token_urlsafe(36)
        for file in (arguments.principals, arguments.token_file):
            file.parent.mkdir(parents=True, exist_ok=True)
        arguments.token_file.write_text(token)
        arguments.token_file.chmod(0o600)
        # The hash-only principal file is read by the dedicated non-root container user.
        arguments.principals.write_text(
            json.dumps(
                {"smoke": {"sha256": hashlib.sha256(token.encode()).hexdigest(), "role": "viewer"}}
            )
        )
        arguments.principals.chmod(0o644)
        return
    if not arguments.evidence or not arguments.url:
        parser.error("--url and --evidence are required for an endpoint check.")
    source = json.loads(arguments.evidence.read_bytes())
    version = source["route"]["champion"]
    model_id = source["route"]["model_id"]
    digest = source["route"]["artifact_sha256"]
    example = next(
        item for item in source["models"] if item["manifest"]["model_version"] == version
    )["evaluation"]["forecast_example"]
    token = arguments.token_file.read_text().strip()
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with client.open(arguments.url + "/readyz", timeout=5) as response:
        assert json.load(response)["status"] == "available"
    url = arguments.url + "/v1/models/" + model_id + "/predict"
    body = json.dumps({"observations": [example]}).encode()
    blocked = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        client.open(blocked, timeout=5)
        raise AssertionError("Anonymous inference was accepted")
    except urllib.error.HTTPError as error:
        assert error.code == 401
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    with client.open(request, timeout=5) as response:
        measured = json.load(response)
    assert measured["model_version"] == version and measured["artifact_sha256"] == digest
    print(
        json.dumps(
            {
                "target": "serving",
                "model_id": model_id,
                "version": version,
                "digest": digest,
                "readiness": "available",
                "anonymous_request": 401,
                "authorized_prediction": 200,
            }
        )
    )


if __name__ == "__main__":
    os.umask(0o077)
    main()
