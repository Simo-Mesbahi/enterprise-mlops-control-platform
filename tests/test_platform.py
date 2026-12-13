from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from mlops.api import create_app
from mlops.common import json_bytes, sha256, utc_now, write_json
from mlops.contracts import (
    FEATURE_SCHEMA,
    FORECAST_MODEL,
    ForecastInput,
    ModelExchange,
    PortableForecast,
)
from mlops.data import (
    SNAPSHOT_SHA,
    DatasetError,
    feature_rows,
    ingest,
    load_snapshot,
    validate_frame,
)
from mlops.drift import measure
from mlops.exchange import verify_exchange
from mlops.registry import Catalog, CatalogError

DATA = Path(__file__).resolve().parents[1] / "data" / "WPU1017.csv"


def test_ingestion_replays_identical_bytes_across_formats(tmp_path):
    csv = ingest(tmp_path, DATA, "2023-12-01", expected_source_digest=SNAPSHOT_SHA)
    frame = load_snapshot(tmp_path, csv["dataset_version"])
    parquet = tmp_path / "series.parquet"
    frame.to_parquet(parquet, index=False)
    assert ingest(tmp_path, parquet, "2023-12-01")["dataset_version"] == csv["dataset_version"]
    json_file = tmp_path / "series.json"
    frame.to_json(json_file, orient="records")
    assert ingest(tmp_path, json_file, "2023-12-01")["dataset_version"] == csv["dataset_version"]
    last = feature_rows(frame)[0][-1]
    assert last.month.isoformat() == "2023-12-01"
    assert last.latest == frame.iloc[-1]["value"]
    assert last.lag_12 == frame.iloc[-13]["value"]


def test_incremental_sql_has_an_explicit_parent(tmp_path):
    previous = ingest(tmp_path, DATA, "2023-12-01")
    path = tmp_path / "incremental.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE observations (month TEXT PRIMARY KEY, value REAL)")
        db.executemany(
            "INSERT INTO observations VALUES (?,?)", [("2024-01-01", 330.0), ("2024-02-01", 340.0)]
        )
    result = ingest(tmp_path, path, "2024-02-01", parent=previous["dataset_version"])
    assert result["rows"] == previous["rows"] + 2
    assert result["parent_dataset_version"] == previous["dataset_version"]
    assert result["dataset_version"] != previous["dataset_version"]


def test_quality_gates_stop_invalid_and_corrupted_data(tmp_path):
    frame = pd.DataFrame(
        {"month": ["2024-01-01", "2024-01-01", "2024-02-29"], "value": [1, None, -2]}
    )
    with pytest.raises(DatasetError) as raised:
        validate_frame(frame)
    assert raised.value.checks["duplicates"] == 1
    assert raised.value.checks["invalid_dates"] == 1
    card = ingest(tmp_path, DATA, "2023-12-01")
    file = tmp_path / "datasets" / card["dataset_version"] / "observations.csv"
    file.write_text("corrupted")
    with pytest.raises(DatasetError, match="digest mismatch"):
        load_snapshot(tmp_path, card["dataset_version"])


def portable(version):
    artifact = PortableForecast(
        format="portable-ridge-forecast/1",
        feature_schema_version=FEATURE_SCHEMA,
        coefficients=(0.1, 0.2, 0.3, 0.1, 0.0, 0.0),
        intercept=version * 0.01,
        blend=0.55,
        return_clip=0.25,
    )
    raw = json_bytes(artifact.model_dump())
    return ModelExchange.model_validate(
        {
            "contract_version": "1.0.0",
            "project": "steelpricing",
            "task": "forecasting",
            "model_id": FORECAST_MODEL,
            "model_version": version,
            "dataset_version": "a" * 64,
            "git_commit": "b" * 40,
            "feature_schema_version": FEATURE_SCHEMA,
            "artifact_sha256": sha256(raw),
            "artifact_format": "portable-ridge-forecast/1",
            "training_timestamp": utc_now(),
            "evaluation_protocol": "test-evaluation",
            "metrics": {"mae": 1.0},
            "approval_status": "validated",
            "deployment_status": "undeployed",
        }
    ), raw


def test_steelpricing_contract_rejects_mismatches_and_unsafe_artifacts(tmp_path):
    manifest, artifact = portable(1)
    envelope = tmp_path / "manifest.json"
    model = tmp_path / "model.json"
    envelope.write_text(manifest.model_dump_json())
    model.write_bytes(artifact)
    assert verify_exchange(envelope, model) == manifest
    model.write_bytes(b"not-a-model")
    with pytest.raises(CatalogError, match="digest"):
        verify_exchange(envelope, model)
    changed = manifest.model_dump(mode="json")
    changed["contract_version"] = "2.0.0"
    envelope.write_text(json.dumps(changed))
    with pytest.raises(ValidationError):
        verify_exchange(envelope, model)


def test_roles_transitions_and_rollback(tmp_path):
    catalog = Catalog(tmp_path)
    for version in (1, 2, 3):
        manifest, artifact = portable(version)
        catalog.register(manifest, artifact, "trainer", evaluated=version < 3)
    with pytest.raises(CatalogError, match="independent"):
        catalog.approve(FORECAST_MODEL, 3, "reviewer", "Rejected offline")
    with pytest.raises(CatalogError, match="own model"):
        catalog.approve(FORECAST_MODEL, 1, "trainer", "Cannot self-approve")
    for version in (1, 2):
        catalog.approve(FORECAST_MODEL, version, "reviewer", "Test approval")
    catalog.publish(FORECAST_MODEL, 1, "operator", "First release", "direct")
    catalog.publish(FORECAST_MODEL, 2, "operator", "Shadow release", "shadow")
    manifest, shadow, generation = catalog.route(FORECAST_MODEL, str(uuid4()))
    assert manifest.model_version == 1
    assert shadow.model_version == 2
    catalog.publish(FORECAST_MODEL, 2, "operator", "Canary release", "canary", 25)
    with pytest.raises(CatalogError, match="changed"):
        catalog.rollback(FORECAST_MODEL, generation, "operator", "Stale rollback")
    catalog.publish(FORECAST_MODEL, 2, "operator", "Promote after test", "direct")
    catalog.rollback(FORECAST_MODEL, catalog.routes()[0]["generation"], "operator", "Test rollback")
    assert catalog.route(FORECAST_MODEL, "test")[0].model_version == 1
    assert catalog.audit()[0]["action"] == "rollback"


def test_api_serves_model_and_denies_writes_and_bounded_payload(tmp_path, monkeypatch):
    monkeypatch.setenv("MLOPS_REQUESTS_PER_MIN", "2")
    token = "test-inference-token-resistant-to-accidental-guess"
    credentials = tmp_path / "credentials.json"
    headers = {"Authorization": f"Bearer {token}"}
    write_json(credentials, {"viewer": {"sha256": sha256(token.encode()), "role": "viewer"}})
    catalog = Catalog(tmp_path)
    manifest, artifact = portable(1)
    catalog.register(manifest, artifact, "trainer", evaluated=True)
    catalog.approve(FORECAST_MODEL, 1, "reviewer", "Test approval")
    catalog.publish(FORECAST_MODEL, 1, "operator", "Test release", "direct")
    base = f"/v1/models/{FORECAST_MODEL}"
    example = {
        "month": "2023-12-01",
        "latest": 350,
        "lag_1": 340,
        "lag_2": 350,
        "lag_3": 360,
        "lag_12": 320,
    }
    with TestClient(create_app(tmp_path, credentials)) as client:
        assert client.get("/readyz").status_code == 200
        assert (
            client.post(
                f"{base}/approve", json={"version": 1, "reason": "test"}, headers=headers
            ).status_code
            == 403
        )
        assert client.post(f"{base}/predict", json={"observations": [example]}).status_code == 401
        result = client.post(
            f"{base}/predict", json={"observations": [example, example]}, headers=headers
        )
        assert result.status_code == 200
        assert result.json()["artifact_sha256"] == manifest.artifact_sha256
        expected = catalog.verify_artifact(manifest).predict(ForecastInput.model_validate(example))
        assert result.json()["predictions"][0]["forecast"] == pytest.approx(expected)
        assert (
            client.post(
                f"{base}/predict", json={"observations": [example]}, headers=headers
            ).status_code
            == 429
        )
        assert (
            client.post(f"{base}/predict", content=b"a" * 33000, headers=headers).status_code == 413
        )


def test_monitoring_distinguishes_controlled_drift_from_small_samples():
    baseline = list(range(100))
    thresholds = {"psi": 0.25, "ks_statistic": 0.25, "js_divergence": 0.10}
    assert measure(baseline, baseline, thresholds)["status"] == "within_thresholds"
    assert measure(baseline, [1, 2, 3], thresholds)["status"] == "insufficient_sample"
    shift = measure(baseline, list(range(200, 300)), thresholds)
    assert shift["flagged"] and shift["wasserstein"] == pytest.approx(200)
