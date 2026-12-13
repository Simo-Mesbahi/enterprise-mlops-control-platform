# Retraining

The replay verifies the injected shift, ingests a newer immutable version of public data, trains a Ridge challenger, evaluates it against persistence and the champion, then records the model in MLflow. The benchmark uses a distinct holdout window for the challenger. Re-executing the same phase and commit reuses the saved fit, evaluation and registration results.

The authorized lab reviewer approves the version. An operator then exercises shadow, 25% canary and direct promotion. The proof runner corrupts only the dedicated local replay artifact and verifies fail-closed serving, rollback and restored inference. Autonomous triggers driven by a live, continuously advancing source and alert routing remain pending.
