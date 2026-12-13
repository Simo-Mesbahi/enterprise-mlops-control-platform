from __future__ import annotations

import fcntl
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .common import COMMIT, json_bytes, read_json, sha256, write_json
from .contracts import FEATURE_SCHEMA, FEATURES, FORECAST_MODEL, ModelExchange, PortableForecast
from .data import (
    SNAPSHOT_SHA,
    SOURCE,
    DatasetError,
    feature_rows,
    ingest,
    load_snapshot,
)
from .registry import Catalog

PROTOCOL = "chronological-fixed-windows-v1"
PLANS = {
    "initial": {"train_end": "2018-12-01", "validation_end": "2021-12-01", "cutoff": "2023-12-01"},
    "retrain": {"train_end": "2021-12-01", "validation_end": "2024-12-01", "cutoff": "2026-10-01"},
}
GATES = {
    "min_test_months": 20,
    "max_mae_vs_persistence": 1.30,
    "max_segment_mae_vs_persistence": 1.65,
    "min_segment_months": 6,
    "max_mae_vs_champion": 1.20,
    "max_inference_p95_ms": 20,
}
CANDIDATES = tuple((alpha, blend) for alpha in (1.0, 10.0, 100.0) for blend in (0.25, 0.55, 1.0))


def job_dir(root: Path, phase: str, commit: str) -> Path:
    if phase not in PLANS or not COMMIT.fullmatch(commit):
        raise ValueError("Invalid training phase or commit. Training requires a full commit SHA.")
    return root / "jobs" / f"{phase}-{commit}"


def acquire(root: Path, source: Path, phase: str, commit: str) -> dict[str, Any]:
    work = job_dir(root, phase, commit)
    try:
        card = ingest(
            root,
            source,
            PLANS[phase]["cutoff"],
            expected_source_digest=SNAPSHOT_SHA,
            source_label=SOURCE,
        )
    except (DatasetError, ValueError, OSError) as exc:
        report = exc.checks if isinstance(exc, DatasetError) else {"error": type(exc).__name__}
        write_json(work / "data-quality.json", {"status": "failed", "checks": report})
        raise
    write_json(work / "data-quality.json", {"status": "passed", "checks": card})
    return card


def samples(root: Path, dataset_version: str, phase: str) -> tuple[Any, Any, Any, Any, Any, Any]:
    observations, y = feature_rows(load_snapshot(root, dataset_version))
    inputs = observations[:-1]
    features = np.asarray([item.features() for item in inputs])
    labels = np.asarray(y)
    latest = np.asarray([item.latest for item in inputs])
    dates = np.array([item.next_month().isoformat() for item in inputs])
    plan = PLANS[phase]
    calendar_available = dates >= "1990-01-01"
    train = (dates <= plan["train_end"]) & calendar_available
    validate = (dates > plan["train_end"]) & (dates <= plan["validation_end"])
    return (
        inputs,
        features,
        labels,
        latest,
        (train, validate, dates > plan["validation_end"]),
        dates,
    )


def fit(root: Path, card: dict[str, Any], phase: str, commit: str) -> dict[str, Any]:
    work = job_dir(root, phase, commit)
    existing = work / "fit.json"
    if existing.exists():
        return read_json(existing)
    start = time.perf_counter()
    _, features, labels, latest, masks, dates = samples(root, card["dataset_version"], phase)
    train, validate, _ = masks
    if train.sum() < 60 or validate.sum() < 24:
        raise ValueError("Insufficient training or validation periods")
    returns = np.log(labels / latest)
    trials = []
    for alpha, blend in CANDIDATES:
        estimator = make_pipeline(StandardScaler(), Ridge(alpha=alpha, solver="svd"))
        estimator.fit(features[train], returns[train])
        changes = np.clip(blend * estimator.predict(features[validate]), -0.25, 0.25)
        predictions = latest[validate] * np.exp(changes)
        trials.append(
            {"alpha": alpha, "blend": blend, "validation_mae": mae(labels[validate], predictions)}
        )
    selected = min(trials, key=lambda run: run["validation_mae"])
    development = train | validate
    estimator = make_pipeline(StandardScaler(), Ridge(alpha=selected["alpha"], solver="svd"))
    estimator.fit(features[development], returns[development])
    scaler, ridge = estimator.steps[0][1], estimator.steps[1][1]
    coefficients = ridge.coef_ / scaler.scale_
    c1, c2, c3, c4, c5, c6 = map(float, coefficients)
    artifact = PortableForecast(
        format="portable-ridge-forecast/1",
        feature_schema_version=FEATURE_SCHEMA,
        coefficients=(c1, c2, c3, c4, c5, c6),
        intercept=float(ridge.intercept_ - scaler.mean_ @ coefficients),
        blend=selected["blend"],
        return_clip=0.25,
    )
    native = estimator.predict(features[development])
    exported = features[development] @ coefficients + artifact.intercept
    np.testing.assert_allclose(native, exported, rtol=0, atol=1e-12)
    outcome = {
        "dataset_version": card["dataset_version"],
        "selected": selected,
        "trials": trials,
        "development_first": str(dates[development][0]),
        "development_last": str(dates[development][-1]),
        "training_rows": int(development.sum()),
        "training_seconds": time.perf_counter() - start,
        "artifact": artifact.model_dump(mode="json"),
    }
    write_json(existing, outcome)
    return outcome


def mae(expected: Any, predicted: Any) -> float:
    return float(np.mean(np.abs(expected - predicted)))


def evaluate(root: Path, fitted: dict[str, Any], phase: str, commit: str) -> dict[str, Any]:
    work = job_dir(root, phase, commit)
    existing = work / "evaluation.json"
    if existing.exists():
        return read_json(existing)
    inputs, _, expected, latest, masks, dates = samples(root, fitted["dataset_version"], phase)
    _, _, test = masks
    truth, baseline = expected[test], latest[test]
    artifact = PortableForecast.model_validate(fitted["artifact"])
    timings, forecasts, points = [], [], []
    selected = [item for item, include in zip(inputs, test, strict=True) if include]
    for item in selected:
        start = time.perf_counter_ns()
        forecasts.append(artifact.predict(item))
        timings.append((time.perf_counter_ns() - start) / 1e6)
    predicted = np.asarray(forecasts)
    baseline_mae = mae(truth, baseline)
    if baseline_mae <= 0 or np.abs(truth).sum() <= 0:
        raise ValueError("Test dataset does not support the declared metrics")
    predicted_mae = mae(truth, predicted)
    metrics = {
        "test_mae": predicted_mae,
        "baseline_mae": baseline_mae,
        "test_wape": float(np.abs(truth - predicted).sum() / np.abs(truth).sum()),
        "baseline_wape": float(np.abs(truth - baseline).sum() / np.abs(truth).sum()),
        "p95_compute_ms": float(np.percentile(timings, 95)),
        "training_seconds": fitted["training_seconds"],
        "validation_mae": fitted["selected"]["validation_mae"],
    }
    segments = {}
    movement = np.abs(truth / baseline - 1)
    for name, mask in (("normal", movement <= 0.025), ("high_movement", movement > 0.025)):
        if mask.sum() >= GATES["min_segment_months"]:
            segment_mae = mae(truth[mask], baseline[mask])
            segments[name] = mae(truth[mask], predicted[mask]) / max(segment_mae, 1e-9)
    champion = None
    if phase == "retrain":
        catalog = Catalog(root)
        deployed, _, _ = catalog.route(FORECAST_MODEL, "retraining-evaluation")
        champion = deployed.model_version
        old_model = catalog.verify_artifact(deployed)
        prior = np.asarray([old_model.predict(item) for item in selected])
        metrics["champion_mae_same_window"] = mae(truth, prior)
    for month, actual, prediction, reference in zip(
        dates[test], truth, predicted, baseline, strict=True
    ):
        points.append(
            {
                "month": str(month),
                "actual": float(actual),
                "forecast": float(prediction),
                "baseline": float(reference),
            }
        )
    gates = {
        "coverage": len(points) >= GATES["min_test_months"],
        "baseline": predicted_mae <= GATES["max_mae_vs_persistence"] * baseline_mae,
        "segment_stability": bool(segments)
        and all(
            error_ratio <= GATES["max_segment_mae_vs_persistence"]
            for error_ratio in segments.values()
        ),
        "compute_latency": metrics["p95_compute_ms"] <= GATES["max_inference_p95_ms"],
        "champion_comparison": champion is None
        or predicted_mae <= (GATES["max_mae_vs_champion"] * metrics["champion_mae_same_window"]),
        "artifact_budget": len(json_bytes(fitted["artifact"])) <= 24_000,
    }
    report = {
        "status": "validated" if all(gates.values()) else "rejected",
        "metrics": metrics,
        "gates": gates,
        "thresholds": GATES,
        "thresholds_sha256": sha256(json_bytes(GATES)),
        "segment_error_ratios": segments,
        "champion_compared": champion,
        "points": points,
        "test_rows": len(points),
        "test_first": points[0]["month"],
        "test_last": points[-1]["month"],
        "protocol": PROTOCOL,
        "forecast_example": feature_rows(load_snapshot(root, fitted["dataset_version"]))[0][
            -1
        ].model_dump(mode="json"),
    }
    write_json(existing, report)
    return report


def clients(root: Path) -> MlflowClient:
    configured = os.getenv("MLFLOW_TRACKING_URI")
    uri = configured or f"sqlite:///{root / 'mlflow.sqlite3'}"
    return MlflowClient(tracking_uri=uri, registry_uri=uri)


def register(
    root: Path,
    card: dict[str, Any],
    fitted: dict[str, Any],
    report: dict[str, Any],
    phase: str,
    commit: str,
    *,
    airflow_run_id: str,
) -> dict[str, Any]:
    work = job_dir(root, phase, commit)
    lock = root / "publish.lock"
    with lock.open("a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        return publish_version(root, card, fitted, report, work, phase, commit, airflow_run_id)


def publish_version(
    root: Path,
    card: dict[str, Any],
    fitted: dict[str, Any],
    report: dict[str, Any],
    work: Path,
    phase: str,
    commit: str,
    airflow_run_id: str,
) -> dict[str, Any]:
    result = work / "registered.json"
    if result.exists():
        return read_json(result)
    client = clients(root)
    experiment = client.get_experiment_by_name(FORECAST_MODEL)
    artifact_root = (
        None if os.getenv("MLFLOW_TRACKING_URI") else (root / "mlflow-artifacts").as_uri()
    )
    experiment_id = (
        experiment.experiment_id
        if experiment
        else client.create_experiment(FORECAST_MODEL, artifact_location=artifact_root)
    )
    key = sha256(json_bytes({"phase": phase, "commit": commit, "dataset": card["dataset_version"]}))
    matches = client.search_runs([experiment_id], f"tags.operation_key = '{key}'", max_results=2)
    if len(matches) > 1:
        raise RuntimeError("Duplicate MLflow operation key")
    run = (
        matches[0]
        if matches
        else client.create_run(
            experiment_id,
            tags={
                "operation_key": key,
                "dataset_version": card["dataset_version"],
                "git_commit": commit,
                "evaluation_protocol": PROTOCOL,
                "airflow_run_id": airflow_run_id,
                "phase": phase,
            },
            run_name=phase,
        )
    )
    raw_artifact = json_bytes(fitted["artifact"])
    run_id = run.info.run_id
    portable_path = work / "portable" / "forecast.json"
    from .common import write_atomic

    write_atomic(portable_path, raw_artifact)
    for field in ("training_rows", "development_first", "development_last"):
        client.log_param(run_id, field, fitted[field])
    for name, value in fitted["selected"].items():
        client.log_param(run_id, f"chosen_{name}", value)
    for name, value in report["metrics"].items():
        client.log_metric(run_id, name, value)
    client.log_dict(run_id, card, "data/dataset-card.json")
    client.log_dict(run_id, report, "evaluation/evaluation.json")
    client.log_dict(run_id, {"trials": fitted["trials"]}, "training/search.json")
    import importlib.metadata
    import platform
    from datetime import UTC, datetime

    versions = {
        name: importlib.metadata.version(name)
        for name in ("numpy", "scikit-learn", "mlflow", "pandas")
    }
    client.log_dict(
        run_id,
        {"python": platform.python_version(), "packages": versions},
        "training/environment.json",
    )
    client.log_artifact(run_id, str(portable_path), "portable")
    try:
        client.get_registered_model(FORECAST_MODEL)
    except MlflowException as exc:
        if exc.error_code != "RESOURCE_DOES_NOT_EXIST":
            raise
        client.create_registered_model(FORECAST_MODEL, description="Monthly public WPU1017 replay.")
    model_versions = [
        item
        for item in client.search_model_versions(f"name = '{FORECAST_MODEL}'")
        if item.run_id == run_id
    ]
    version = (
        model_versions[0]
        if model_versions
        else client.create_model_version(
            FORECAST_MODEL,
            source=run.info.artifact_uri.rstrip("/") + "/portable",
            run_id=run_id,
        )
    )
    manifest = ModelExchange(
        contract_version="1.0.0",
        model_id=FORECAST_MODEL,
        model_version=int(version.version),
        project="public-steel-benchmark",
        task="forecasting",
        dataset_version=card["dataset_version"],
        git_commit=commit,
        feature_schema_version=FEATURE_SCHEMA,
        artifact_sha256=sha256(raw_artifact),
        artifact_format="portable-ridge-forecast/1",
        training_timestamp=datetime.fromtimestamp(run.info.start_time / 1000, UTC),
        evaluation_protocol=PROTOCOL,
        metrics=report["metrics"],
        approval_status=report["status"],
        deployment_status="undeployed",
        mlflow_run_id=run_id,
    )
    model_card = {
        "manifest": manifest.model_dump(mode="json"),
        "intended_use": "Historical demonstration on the US Producer Price Index for Steel Mill Products.",
        "limitations": [
            "Retrospective benchmark",
            "Historical vintages and label arrival timestamps unavailable",
            "No commercial transaction data",
        ],
        "features": list(FEATURES),
        "training": {key: value for key, value in fitted.items() if key != "artifact"},
        "evaluation": {
            key: value for key, value in report.items() if key not in {"points", "forecast_example"}
        },
    }
    client.log_dict(run_id, model_card, "governance/model-card.json")
    client.set_model_version_tag(
        FORECAST_MODEL, version.version, "artifact_sha256", manifest.artifact_sha256
    )
    client.set_model_version_tag(
        FORECAST_MODEL, version.version, "offline_quality", report["status"]
    )
    client.set_terminated(run_id)
    Catalog(root).register(
        manifest, raw_artifact, "airflow-training", evaluated=report["status"] == "validated"
    )
    registered = {"manifest": manifest.model_dump(mode="json"), "airflow_run_id": airflow_run_id}
    write_json(work / "model-card.json", model_card)
    write_json(result, registered)
    return registered


def sync_aliases(root: Path) -> None:
    client = clients(root)
    for route in Catalog(root).routes():
        model_id = route["model_id"]
        client.set_registered_model_alias(model_id, "champion", str(route["champion"]))
        if route["challenger"]:
            client.set_registered_model_alias(model_id, "challenger", str(route["challenger"]))
        else:
            try:
                client.delete_registered_model_alias(model_id, "challenger")
            except MlflowException as exc:
                if exc.error_code != "RESOURCE_DOES_NOT_EXIST":
                    raise
