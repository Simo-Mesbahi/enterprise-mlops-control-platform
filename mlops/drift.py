from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.spatial.distance import jensenshannon
from scipy.stats import ks_2samp, wasserstein_distance

from .common import utc_now, write_json
from .contracts import FEATURES, FORECAST_MODEL
from .data import feature_rows, load_snapshot
from .registry import Catalog

MIN_SAMPLES = 24
REPLAY_WINDOWS = 12
THRESHOLDS = {"psi": 0.25, "ks_statistic": 0.25, "js_divergence": 0.10}
FEATURE_THRESHOLDS = dict.fromkeys(FEATURES, THRESHOLDS)


def measure(reference: Any, current: Any, thresholds: dict[str, float]) -> dict[str, Any]:
    ref = np.asarray(reference, dtype=float)
    cur = np.asarray(current, dtype=float)
    usable_ref, usable_cur = ref[np.isfinite(ref)], cur[np.isfinite(cur)]
    result = {
        "reference_missing": float(1 - len(usable_ref) / max(len(ref), 1)),
        "current_missing": float(1 - len(usable_cur) / max(len(cur), 1)),
    }
    if min(len(usable_ref), len(usable_cur)) < MIN_SAMPLES:
        return {**result, "status": "insufficient_sample", "flagged": False}
    interior = np.unique(np.quantile(usable_ref, np.linspace(0.1, 0.9, 9)))
    bins = np.concatenate(([-np.inf], interior, [np.inf]))
    ref_hist = np.histogram(usable_ref, bins=bins)[0].astype(float) + 0.5
    cur_hist = np.histogram(usable_cur, bins=bins)[0].astype(float) + 0.5
    ref_prob, cur_prob = ref_hist / ref_hist.sum(), cur_hist / cur_hist.sum()
    ks = ks_2samp(usable_ref, usable_cur, method="auto")
    psi = float(np.sum((cur_prob - ref_prob) * np.log(cur_prob / ref_prob)))
    js = float(jensenshannon(ref_prob, cur_prob, base=2) ** 2)
    result = {
        **result,
        "psi": psi,
        "ks_statistic": float(ks.statistic),
        "ks_p_value": float(ks.pvalue),
        "js_divergence": js,
        "wasserstein": float(wasserstein_distance(usable_ref, usable_cur)),
    }
    flagged = (
        (
            psi >= thresholds["psi"]
            and ks.statistic >= thresholds["ks_statistic"]
            and ks.pvalue < 0.01
        )
        or js >= thresholds["js_divergence"]
        or result["current_missing"] - result["reference_missing"] >= 0.10
    )
    return {
        **result,
        "status": "drift" if flagged else "within_thresholds",
        "flagged": bool(flagged),
    }


def run_monitoring(root: Path, dataset_version: str, *, replay: bool) -> dict[str, Any]:
    frame = load_snapshot(root, dataset_version)
    observations, labels = feature_rows(frame)
    manifest, _, _ = Catalog(root).route(FORECAST_MODEL, "monitor")
    model = Catalog(root).verify_artifact(manifest)
    columns = [*FEATURES, "forecast", "residual"]
    rows = []
    for item, actual in zip(observations[:-1], labels, strict=True):
        prediction = model.predict(item)
        rows.append([*item.features(), prediction, actual - prediction])
    values = np.asarray(rows, dtype=float)
    reference = values[-96:-24]
    current = values[-24:].copy()
    replay_perf = None
    if replay:
        rng = np.random.default_rng(42)
        shifted = reference[:, 0] + max(0.12, 4 * float(np.std(reference[:, 0])))
        control_hits, drift_hits, samples_until_flag = 0, 0, None
        for _ in range(REPLAY_WINDOWS):
            indices = rng.integers(0, len(reference), size=MIN_SAMPLES)
            control_hits += measure(reference[:, 0], reference[indices, 0], THRESHOLDS)["flagged"]
            drift_hits += measure(reference[:, 0], shifted[indices], THRESHOLDS)["flagged"]
        for sample_count in range(MIN_SAMPLES, len(shifted) + 1):
            if measure(reference[:, 0], shifted[:sample_count], THRESHOLDS)["flagged"]:
                samples_until_flag = sample_count
                break
        replay_perf = {
            "windows": REPLAY_WINDOWS,
            "detection_rate": drift_hits / REPLAY_WINDOWS,
            "false_positive_rate": control_hits / REPLAY_WINDOWS,
            "samples_to_detection": samples_until_flag,
            "seed": 42,
            "injected_feature": "change_1",
        }
        current[:, 0] += max(0.12, 4 * float(np.std(reference[:, 0])))
    thresholds = {**FEATURE_THRESHOLDS, "residual": THRESHOLDS, "forecast": THRESHOLDS}
    features = {
        name: measure(reference[:, index], current[:, index], thresholds[name])
        for index, name in enumerate(columns)
    }
    output = {
        "scenario": "injected_shift_replay" if replay else "historical_window",
        "model_id": manifest.model_id,
        "model_version": manifest.model_version,
        "dataset_version": dataset_version,
        "reference_samples": len(reference),
        "current_samples": len(current),
        "dataset_last_month": str(frame.iloc[-1]["month"]),
        "feature_drift_detected": any(features[name]["flagged"] for name in FEATURES),
        "features": features,
        "controlled_replay": replay_perf,
        "observed_at": utc_now(),
        "alert_status": "review"
        if any(item["flagged"] for item in features.values())
        else "normal",
    }
    directory = root / "monitoring"
    write_json(directory / f"{output['scenario']}.json", output)

    from evidently import Dataset, Report
    from evidently.presets import DataDriftPreset

    # Evidently complements the explicit gates and retains the observed distributions.
    evidently_report = Report([DataDriftPreset()], include_tests=False).run(
        current_data=Dataset.from_pandas(pd.DataFrame(current[:, :6], columns=list(FEATURES))),
        reference_data=Dataset.from_pandas(pd.DataFrame(reference[:, :6], columns=list(FEATURES))),
    )
    directory.mkdir(exist_ok=True, parents=True)
    evidently_report.save_html(str(directory / f"{output['scenario']}.html"))
    return output
