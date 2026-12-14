"""Verify and score bounded numeric SteelPricing candidates without loading executable artifacts."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from .contracts import Contract, ModelExchange, Sha256

MAX_BUNDLE_BYTES = 131_072
FORMAT = "steelpricing-portable/1"
SCHEMA = "steelpricing-numeric-v1"
TASKS = {
    "demand-forecast": (
        "forecasting",
        "linear",
        ("trend", "season_sin", "season_cos", "last_year_tons_div_1000"),
    ),
    "price-elasticity": ("regression", "linear", ("log_price_ratio", "market_signal")),
    "quotation-acceptance": (
        "classification",
        "logistic",
        ("price_premium", "volume_100t", "lead_time_10d", "segment_1", "segment_2"),
    ),
    "customer-segmentation": (
        "clustering",
        "centroids",
        ("volume_index", "frequency_index", "sensitivity_index"),
    ),
    "pricing-optimization": (
        "optimization",
        "grid",
        ("market_price", "unit_cost", "volume_100t", "lead_time_10d", "segment_1", "segment_2"),
    ),
}
Number = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=-10_000, le=10_000)]


class SteelInput(Contract):
    values: Annotated[list[Number], Field(min_length=2, max_length=6)]


class Entry(Contract):
    manifest: ModelExchange
    artifact_json: str = Field(max_length=8192)
    example: list[Number] = Field(min_length=2, max_length=6)


class Dataset(Contract):
    kind: str = Field(pattern=r"^synthetic$")
    seed: int = Field(ge=0, le=2**32 - 1)
    sha256: Sha256


class ChartRow(Contract):
    month_index: int = Field(ge=0)
    observed_tons: Number
    forecast_tons: Number


class Bundle(Contract):
    release_version: int = Field(ge=1, le=1, strict=True)
    dataset: Dataset
    models: list[Entry] = Field(min_length=5, max_length=5)
    demand_chart: list[ChartRow] = Field(min_length=1, max_length=120)


@dataclass(frozen=True)
class VerifiedCandidate:
    entry: Entry
    artifact: dict[str, Any]


def bounded(value: Any, minimum: float, maximum: float) -> bool:
    return type(value) in (float, int) and minimum <= value <= maximum


def artifact_shape(artifact: Any, model_id: str) -> None:
    _, kind, features = TASKS[model_id]
    if (
        not isinstance(artifact, dict)
        or artifact.get("kind") != kind
        or artifact.get("features") != list(features)
    ):
        raise ValueError(f"{model_id}: artifact schema mismatch")
    if kind in {"linear", "logistic"}:
        weights = artifact.get("weights")
        if (
            set(artifact) != {"kind", "features", "weights", "intercept"}
            or not isinstance(weights, list)
            or len(weights) != len(features)
            or not all(bounded(value, -10_000, 10_000) for value in weights)
            or not bounded(artifact.get("intercept"), -10_000, 10_000)
        ):
            raise ValueError(f"{model_id}: invalid numeric parameters")
    elif kind == "centroids":
        centers = artifact.get("centers")
        if (
            set(artifact) != {"kind", "features", "centers"}
            or not isinstance(centers, list)
            or len(centers) != 3
            or any(
                not isinstance(center, list)
                or len(center) != len(features)
                or not all(bounded(value, 0, 1) for value in center)
                for center in centers
            )
        ):
            raise ValueError(f"{model_id}: invalid centroids")
    else:
        if (
            set(artifact)
            != {
                "kind",
                "features",
                "quote",
                "steps",
                "min_margin_rate",
                "min_premium",
                "max_premium",
            }
            or type(artifact["steps"]) is not int
            or not 2 <= artifact["steps"] <= 201
            or not bounded(artifact["min_margin_rate"], 0, 0.50)
            or not bounded(artifact["min_premium"], -0.5, 0)
            or not bounded(artifact["max_premium"], 0, 0.5)
        ):
            raise ValueError(f"{model_id}: invalid constraints")
        artifact_shape(artifact["quote"], "quotation-acceptance")


def probability(artifact: dict[str, Any], inputs: list[float]) -> float:
    return 1 / (1 + math.exp(-max(-60, min(60, linear(artifact, inputs)))))


def linear(artifact: dict[str, Any], inputs: list[float]) -> float:
    return float(
        artifact["intercept"]
        + sum(weight * point for weight, point in zip(artifact["weights"], inputs, strict=True))
    )


def check_inputs(model_id: str, inputs: list[float]) -> None:
    domains: dict[str, list[tuple[float, float]]] = {
        "demand-forecast": [(0, 10), (-1, 1), (-1, 1), (0, 100)],
        "price-elasticity": [(-1, 1), (-1, 1)],
        "quotation-acceptance": [(-0.5, 0.5), (0.1, 2), (0.2, 1.8), (0, 1), (0, 1)],
        "customer-segmentation": [(0, 1)] * 3,
        "pricing-optimization": [(100, 5000), (1, 5000), (0.1, 2), (0.2, 1.8), (0, 1), (0, 1)],
    }
    ranges = domains[model_id]
    if len(inputs) != len(ranges) or not all(
        bounded(value, low, high) for value, (low, high) in zip(inputs, ranges, strict=True)
    ):
        raise ValueError(f"{model_id}: features outside the declared domain")
    if model_id in {"quotation-acceptance", "pricing-optimization"} and (
        any(value not in {0, 1} for value in inputs[-2:]) or sum(inputs[-2:]) > 1
    ):
        raise ValueError(f"{model_id}: invalid customer profile")


def score(candidate: VerifiedCandidate, inputs: list[float]) -> dict[str, Any]:
    model_id = candidate.entry.manifest.model_id
    check_inputs(model_id, inputs)
    artifact = candidate.artifact
    kind = artifact["kind"]
    if kind == "linear":
        return {"value": linear(artifact, inputs)}
    if kind == "logistic":
        return {"probability": probability(artifact, inputs)}
    if kind == "centroids":
        distances = [
            sum((left - right) ** 2 for left, right in zip(center, inputs, strict=True))
            for center in artifact["centers"]
        ]
        return {"segment": distances.index(min(distances)) + 1}
    market, cost, *quote_inputs = inputs
    lower = math.ceil(
        max(market * (1 + artifact["min_premium"]), cost / (1 - artifact["min_margin_rate"])) * 100
    )
    upper = math.floor(market * (1 + artifact["max_premium"]) * 100)
    if lower > upper:
        return {"feasible": False}

    def evaluate(cents: int) -> dict[str, float]:
        price = cents / 100
        acceptance = probability(artifact["quote"], [price / market - 1, *quote_inputs])
        return {
            "price": price,
            "probability": acceptance,
            "expected_contribution": (price - cost) * acceptance * quote_inputs[0] * 100,
        }

    baseline = evaluate(min(upper, max(lower, math.floor(market * 100 + 0.5))))
    divisor = artifact["steps"] - 1
    candidates = (
        evaluate((2 * lower * divisor + 2 * (upper - lower) * i + divisor) // (2 * divisor))
        for i in range(artifact["steps"])
    )
    best = max(baseline, *candidates, key=lambda row: row["expected_contribution"])
    return {
        "feasible": True,
        **best,
        "baseline": baseline,
        "margin_rate": (best["price"] - cost) / best["price"],
        "price_floor": lower / 100,
        "price_ceiling": upper / 100,
    }


def verify_bundle(path: Path, expected_digest: str) -> tuple[Bundle, dict[str, VerifiedCandidate]]:
    with path.open("rb") as source:
        raw = source.read(MAX_BUNDLE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_BYTES or not hmac.compare_digest(
        hashlib.sha256(raw).hexdigest(), expected_digest
    ):
        raise ValueError("Bundle digest or size mismatch")
    bundle = Bundle.model_validate_json(raw)
    verified = {}
    commits = set()
    for entry in bundle.models:
        manifest = entry.manifest
        model_id = manifest.model_id
        if (
            model_id not in TASKS
            or model_id in verified
            or manifest.task != TASKS[model_id][0]
            or manifest.project != "steelpricing"
            or manifest.dataset_version != bundle.dataset.sha256
            or manifest.artifact_format != FORMAT
            or manifest.feature_schema_version != SCHEMA
            or manifest.approval_status != "candidate"
            or manifest.deployment_status != "undeployed"
            or manifest.mlflow_run_id is not None
        ):
            raise ValueError(f"{model_id}: incompatible manifest or preapproved candidate")
        if not hmac.compare_digest(
            hashlib.sha256(entry.artifact_json.encode()).hexdigest(), manifest.artifact_sha256
        ):
            raise ValueError(f"{model_id}: artifact hash mismatch")
        try:
            artifact = json.loads(entry.artifact_json)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise ValueError(f"{model_id}: invalid artifact JSON") from exc
        artifact_shape(artifact, model_id)
        candidate = VerifiedCandidate(entry, artifact)
        score(candidate, entry.example)
        verified[model_id] = candidate
        commits.add(manifest.git_commit)
    if (
        len(commits) != 1
        or verified["pricing-optimization"].artifact["quote"]
        != verified["quotation-acceptance"].artifact
    ):
        raise ValueError("Mixed producer commits or unmatched optimizer quote artifact")
    return bundle, verified
