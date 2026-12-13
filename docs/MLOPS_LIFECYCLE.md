# MLOps lifecycle

The immutable dataset is addressed by the SHA-256 of its canonical CSV. Each model links the snapshot, checked-out Git commit, planned time windows, model card, feature contract, environment and MLflow run. Validation requires monthly dates, contiguous observations, finite and bounded values, no duplicates, and the expected final observation month.

The one-step forecast uses features available at the last observation: recent log changes, 3- and 12-month momentum and calendar seasonality. The training code uses the same feature transformation as FastAPI. The portable export folds StandardScaler into the Ridge coefficients. The parity check verifies equivalence to numerical tolerance.

The validation windows select alpha and shrinkage. Initial development ends in 2021 and reserves 2022–2023. Retraining development ends in 2024 and reserves 2025–October 2026. Comparison with the incumbent occurs on the challenger window. Use a newly reserved observation window for future model-selection decisions.

All serving changes require a prior offline gate and separate reviewer credentials. MLflow aliases reflect the release catalog after reconciliation.
