from __future__ import annotations

import math
from datetime import date, datetime
from typing import Annotated, Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

ModelId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")]
Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
GitCommit = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
Version = Annotated[int, Field(strict=True, gt=0)]
ValidatedIndex = Annotated[float, Field(strict=True, ge=0.1, le=5000, allow_inf_nan=False)]
Finite = Annotated[float, Field(strict=True, allow_inf_nan=False)]
FEATURES = ("change_1", "change_2", "momentum_3", "momentum_12", "month_sin", "month_cos")
FEATURE_SCHEMA: Final = "steel-monthly-lags/1.0"
FORECAST_MODEL = "steel-mill-ppi-forecast"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ForecastInput(Contract):
    month: date = Field(description="Month of the latest available observation, first day")
    latest: ValidatedIndex
    lag_1: ValidatedIndex
    lag_2: ValidatedIndex
    lag_3: ValidatedIndex
    lag_12: ValidatedIndex

    @model_validator(mode="after")
    def enforce_domain(self) -> ForecastInput:
        if self.month.day != 1 or not 1939 <= self.month.year <= 2099:
            raise ValueError("month must be a month start between 1939 and 2099")
        values = (self.latest, self.lag_1, self.lag_2, self.lag_3, self.lag_12)
        if max(values) / min(values) > 8:
            raise ValueError("lags are outside their supported relative range")
        return self

    def features(self) -> tuple[float, ...]:
        angle = self.month.month * math.tau / 12
        return (
            math.log(self.latest / self.lag_1),
            math.log(self.lag_1 / self.lag_2),
            math.log(self.latest / self.lag_3),
            math.log(self.latest / self.lag_12),
            math.sin(angle),
            math.cos(angle),
        )

    def next_month(self) -> date:
        return date(self.month.year + (self.month.month == 12), self.month.month % 12 + 1, 1)


class PortableForecast(Contract):
    format: Literal["portable-ridge-forecast/1"]
    feature_schema_version: Literal["steel-monthly-lags/1.0"]
    coefficients: tuple[Finite, Finite, Finite, Finite, Finite, Finite]
    intercept: Finite
    blend: float = Field(ge=0, le=1, allow_inf_nan=False)
    return_clip: float = Field(gt=0, le=0.5, allow_inf_nan=False)

    def predict(self, observation: ForecastInput) -> float:
        linear = self.intercept + sum(
            coefficient * feature
            for coefficient, feature in zip(self.coefficients, observation.features(), strict=True)
        )
        log_change = max(-self.return_clip, min(self.return_clip, self.blend * linear))
        return observation.latest * math.exp(log_change)


class ModelExchange(Contract):
    contract_version: Literal["1.0.0"]
    model_id: ModelId
    model_version: Version
    project: ModelId
    task: Literal["forecasting", "classification", "regression", "clustering", "optimization"]
    dataset_version: Sha256
    git_commit: GitCommit
    feature_schema_version: Annotated[str, Field(min_length=3, max_length=80)]
    artifact_sha256: Sha256
    artifact_format: Annotated[str, Field(min_length=3, max_length=80)]
    training_timestamp: AwareDatetime
    evaluation_protocol: Annotated[str, Field(min_length=3, max_length=120)]
    metrics: dict[str, Finite] = Field(min_length=1, max_length=60)
    approval_status: Literal["candidate", "validated", "approved", "rejected", "archived"]
    deployment_status: Literal["undeployed", "shadow", "canary", "deployed", "rolled_back"]
    mlflow_run_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")] | None = None

    @model_validator(mode="after")
    def prevent_future_timestamp(self) -> ModelExchange:
        if self.training_timestamp > datetime.now(self.training_timestamp.tzinfo):
            raise ValueError("training_timestamp is in the future")
        return self


class PredictRequest(Contract):
    observations: list[ForecastInput] = Field(min_length=1, max_length=64)
    version: Version | None = None
