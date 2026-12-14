"""Ingest verified producer candidates into the MLflow exchange experiment."""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
from typing import Any

from .steelpricing import score, verify_bundle
from .training import clients

EXPERIMENT = "steelpricing-candidate-exchange"


def record_candidates(root: Path, bundle_path: Path, digest: str) -> dict[str, Any]:
    bundle, candidates = verify_bundle(bundle_path, digest)
    root.mkdir(exist_ok=True, parents=True)
    with (root / "steelpricing-import.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        client = clients(root)
        experiment = client.get_experiment_by_name(EXPERIMENT)
        location = (
            None
            if os.getenv("MLFLOW_TRACKING_URI")
            else (root.resolve() / "mlflow-artifacts").as_uri()
        )
        experiment_id = (
            experiment.experiment_id
            if experiment
            else client.create_experiment(EXPERIMENT, artifact_location=location)
        )
        receipt: dict[str, Any] = {
            "bundle_sha256": digest,
            "dataset_sha256": bundle.dataset.sha256,
            "candidates": {},
        }
        for model_id, candidate in candidates.items():
            entry = candidate.entry
            manifest = entry.manifest
            key = digest + ":" + model_id
            matches = client.search_runs(
                [experiment_id], filter_string=f"tags.exchange_key = '{key}'", max_results=2
            )
            if len(matches) > 1:
                raise RuntimeError(f"Duplicate MLflow runs for {model_id}")
            previous = matches[0] if matches else None
            if previous is None:
                previous = client.create_run(
                    experiment_id,
                    tags={
                        "exchange_key": key,
                        "producer_commit": manifest.git_commit,
                        "artifact_sha256": manifest.artifact_sha256,
                        "model_id": model_id,
                        "approval_status": "candidate",
                        "evaluation_source": "synthetic",
                    },
                    run_name=model_id,
                )
            run_id = previous.info.run_id
            if previous.info.status != "FINISHED":
                for metric, value in manifest.metrics.items():
                    client.log_metric(run_id, metric, value)
                client.log_dict(run_id, manifest.model_dump(mode="json"), "manifest.json")
                client.log_text(run_id, entry.artifact_json, "artifact.json")
                client.log_dict(
                    run_id,
                    {"features": entry.example, "output": score(candidate, entry.example)},
                    "inference.json",
                )
                client.set_terminated(run_id)
            receipt["candidates"][model_id] = {
                "run_id": run_id,
                "artifact_sha256": manifest.artifact_sha256,
            }
        return receipt


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(record_candidates(args.root.resolve(), args.bundle, args.sha256), indent=2))


if __name__ == "__main__":
    main()
