from __future__ import annotations

import math
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from .common import read_json, require_digest, sha256, write_atomic, write_json
from .contracts import ForecastInput

SOURCE = "https://fred.stlouisfed.org/series/WPU1017"
SNAPSHOT_SHA = "8daf0ca66e3eeb0543e44c12f910739f0f855bef370a9d44f8e98bbb302a80a5"
MAX_INPUT_BYTES = 20 * 1024 * 1024
MAX_SNAPSHOT_ROWS = 1200


class DatasetError(ValueError):
    def __init__(self, checks: dict[str, Any]):
        self.checks = checks
        super().__init__(f"Dataset quality gates failed: {checks}")


def month_start(value: str) -> date:
    parsed = date.fromisoformat(value)
    if not 1939 <= parsed.year <= 2099 or parsed.day != 1 or parsed.isoformat() != value:
        raise ValueError("Expected an ISO month start")
    return parsed


def read_source(path: Path, *, after: str | None = None) -> pd.DataFrame:
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError("Dataset exceeds the input limit")
    if path.suffix == ".csv":
        raw = pd.read_csv(path, dtype={"month": str, "observation_date": str})
    elif path.suffix == ".json":
        raw = pd.read_json(path, convert_dates=False)
    elif path.suffix == ".parquet":
        import pyarrow.parquet as pq

        parquet = pq.ParquetFile(path)
        if parquet.metadata.num_rows > MAX_SNAPSHOT_ROWS or parquet.metadata.num_columns != 2:
            raise ValueError("Parquet snapshot dimensions exceed the dataset contract")
        raw = parquet.read().to_pandas()
    elif path.suffix in {".sqlite", ".sqlite3", ".db"}:
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            raw = pd.read_sql_query(
                "SELECT month, value FROM observations WHERE month > ? ORDER BY month LIMIT ?",
                db,
                params=(after or "", MAX_SNAPSHOT_ROWS + 1),
            )
    else:
        raise ValueError("Expected CSV, JSON, Parquet, or a SQLite observations database")
    if list(raw.columns) == ["observation_date", "WPU1017"]:
        raw.columns = ["month", "value"]
    return raw


def validate_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if list(frame.columns) != ["month", "value"]:
        raise DatasetError(
            {"schema": {"expected": ["month", "value"], "observed": list(frame.columns)}}
        )
    if not 1 <= len(frame) <= MAX_SNAPSHOT_ROWS:
        raise DatasetError({"rows": len(frame)})
    missing = {str(key): int(value) for key, value in frame.isna().sum().items()}
    months = frame["month"].map(str)
    valid = (
        months.str.fullmatch(r"\d{4}-\d{2}-01")
        & pd.to_datetime(months, format="%Y-%m-%d", errors="coerce").notna()
    )
    valid &= months.str.slice(0, 4).between("1939", "2099")
    values = pd.to_numeric(frame["value"], errors="coerce")
    valid_value = values.map(lambda item: isinstance(item, int | float) and math.isfinite(item))
    valid_value &= values.between(0.1, 5000) & ~frame["value"].map(
        lambda value: isinstance(value, bool)
    )
    checks = {
        "missing": missing,
        "invalid_dates": int((~valid).sum()),
        "invalid_values": int((~valid_value).sum()),
        "duplicates": int(months.duplicated().sum()),
    }
    if any(missing.values()) or any(
        checks[key] for key in ("invalid_dates", "invalid_values", "duplicates")
    ):
        raise DatasetError(checks)
    return pd.DataFrame({"month": months, "value": values.astype(float)}).sort_values(
        "month", ignore_index=True
    )


def dataset_path(root: Path, version: str) -> Path:
    return root / "datasets" / require_digest(version) / "observations.csv"


def load_snapshot(root: Path, version: str) -> pd.DataFrame:
    path = dataset_path(root, version)
    if sha256(path.read_bytes()) != version:
        raise DatasetError({"integrity": "snapshot digest mismatch"})
    return validate_frame(read_source(path))


def ingest(
    root: Path,
    source: Path,
    cutoff: str,
    *,
    parent: str | None = None,
    expected_source_digest: str | None = None,
    source_label: str = "user-supplied",
) -> dict[str, Any]:
    cutoff_month = month_start(cutoff)
    source_digest = (
        sha256(source.read_bytes()) if source.stat().st_size <= MAX_INPUT_BYTES else None
    )
    if not source_digest or (expected_source_digest and source_digest != expected_source_digest):
        raise DatasetError({"source_integrity": "source too large or digest mismatch"})
    previous = load_snapshot(root, parent) if parent else None
    cursor = str(previous.iloc[-1]["month"]) if previous is not None else None
    frame = validate_frame(read_source(source, after=cursor))
    frame = frame[frame["month"] <= cutoff_month.isoformat()]
    if previous is not None:
        if (frame["month"] <= cursor).any():
            raise DatasetError({"incremental": "source contains months at or before the cursor"})
        frame = pd.concat([previous, frame], ignore_index=True)
    if len(frame) < 72 or str(frame.iloc[-1]["month"]) != cutoff:
        raise DatasetError({"coverage": {"rows": len(frame), "expected_latest_month": cutoff}})
    expected_months = pd.date_range(str(frame.iloc[0]["month"]), cutoff, freq="MS")
    if len(expected_months) != len(frame):
        raise DatasetError(
            {"continuity": {"expected_months": len(expected_months), "observed": len(frame)}}
        )
    ratios = frame["value"] / frame["value"].shift(1)
    if not ratios.dropna().between(0.5, 2).all():
        raise DatasetError({"outliers": "monthly change beyond the configured domain"})
    contents = frame.to_csv(index=False, lineterminator="\n").encode()
    version = sha256(contents)
    path = dataset_path(root, version)
    write_atomic(path, contents)
    card = {
        "dataset_version": version,
        "source": source_label,
        "source_sha256": source_digest,
        "parent_dataset_version": parent,
        "rows": len(frame),
        "first_month": str(frame.iloc[0]["month"]),
        "last_month": cutoff,
        "schema": "monthly-index/1.0",
        "unit": "index points for WPU1017, 1982=100",
        "availability": "Observation months. Historical vintage and actual release dates are unavailable.",
    }
    card_path = path.with_name("dataset-card.json")
    if card_path.exists():
        original = read_json(card_path)
        if any(
            original[key] != card[key]
            for key in ("dataset_version", "rows", "first_month", "last_month")
        ):
            raise DatasetError({"card_integrity": "conflicting snapshot metadata"})
    else:
        write_json(card_path, card)
    return card


def feature_rows(frame: pd.DataFrame) -> tuple[list[ForecastInput], list[float]]:
    months = frame["month"].tolist()
    values = frame["value"].tolist()
    observations = []
    for index in range(12, len(frame)):
        observations.append(
            ForecastInput(
                month=month_start(months[index]),
                latest=values[index],
                lag_1=values[index - 1],
                lag_2=values[index - 2],
                lag_3=values[index - 3],
                lag_12=values[index - 12],
            )
        )
    return observations, values[13:]
