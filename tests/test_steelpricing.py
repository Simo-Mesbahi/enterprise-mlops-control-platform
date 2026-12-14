import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mlops.api import create_app
from mlops.steelpricing import score, verify_bundle
from mlops.steelpricing_tracking import record_candidates

FIXTURE = Path(__file__).parent / "fixtures" / "steelpricing-bundle.json"
SHA = "83662421ea864745126f00dd18349d940541e7da24125394b1e8ab15333a8797"


def test_release_hash_and_five_reference_predictions(tmp_path):
    _, models = verify_bundle(FIXTURE, SHA)
    assert len(models) == 5
    results = {
        name: score(candidate, candidate.entry.example) for name, candidate in models.items()
    }
    assert results["demand-forecast"]["value"] > 0
    assert 0 < results["quotation-acceptance"]["probability"] < 1
    assert 1 <= results["customer-segmentation"]["segment"] <= 3
    assert results["pricing-optimization"]["margin_rate"] >= 0.08
    assert not score(models["pricing-optimization"], [400, 900, 0.72, 0.8, 1, 0])["feasible"]

    raw = json.loads(FIXTURE.read_bytes())
    raw["models"][0]["artifact_json"] += " "
    corrupt = tmp_path / "bundle.json"
    changed = json.dumps(raw).encode()
    corrupt.write_bytes(changed)
    with pytest.raises(ValueError, match="Bundle digest"):
        verify_bundle(corrupt, SHA)
    with pytest.raises(ValueError, match="artifact hash"):
        verify_bundle(corrupt, hashlib.sha256(changed).hexdigest())


def test_mlflow_import_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    first = record_candidates(tmp_path, FIXTURE, SHA)
    second = record_candidates(tmp_path, FIXTURE, SHA)
    assert len(first["candidates"]) == 5
    assert second == first


def test_candidate_route_checks_roles_and_domain(tmp_path, monkeypatch):
    monkeypatch.setenv("MLOPS_STEELPRICING_BUNDLE", str(FIXTURE))
    monkeypatch.setenv("MLOPS_STEELPRICING_SHA256", SHA)
    credentials = tmp_path / "principals.json"
    tokens = {name: name * 10 for name in ("reviewer", "viewer")}
    credentials.write_text(
        json.dumps(
            {
                role: {
                    "role": role,
                    "sha256": hashlib.sha256(token.encode()).hexdigest(),
                }
                for role, token in tokens.items()
            }
        )
    )
    with TestClient(create_app(tmp_path, credentials)) as client:
        for name, candidate in verify_bundle(FIXTURE, SHA)[1].items():
            route = "/v1/candidates/steelpricing/" + name + "/predict"
            body = {"values": candidate.entry.example}
            assert client.post(route, json=body).status_code == 401
            assert (
                client.post(
                    route, json=body, headers={"Authorization": "Bearer " + tokens["viewer"]}
                ).status_code
                == 403
            )
            response = client.post(
                route, json=body, headers={"Authorization": "Bearer " + tokens["reviewer"]}
            )
            assert response.status_code == 200 and response.json()["approval_status"] == "candidate"
            invalid = client.post(
                route,
                json={"values": [9999] * len(body["values"])},
                headers={"Authorization": "Bearer " + tokens["reviewer"]},
            )
            assert invalid.status_code == 422
