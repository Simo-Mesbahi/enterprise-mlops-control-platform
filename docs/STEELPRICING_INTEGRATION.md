# SteelPricing Intelligence Studio

| Workload | Integration state |
| --- | --- |
| Demand Forecasting | Exchange envelope implemented. Portable scorer currently supports a specific monthly-lag Ridge model. Producer artifact pending. |
| Quotation Acceptance Prediction | Metadata task type defined. Classifier artifact and serving adapter pending. |
| Price Elasticity | Metadata task type defined. Estimand, artifact and dataset pending. |
| Customer Segmentation | Metadata task type defined. Segment contract, artifact and dataset pending. |
| Pricing Optimization | Metadata task type defined. Constraint and solver contract, artifact and dataset pending. |

The producer should export the versioned manifest, data card, model card, offline evaluation and reproducible artifact. The envelope contains model ID/version, dataset version, commit, feature schema version, artifact hash, training timestamp, evaluation protocol, metrics, approval and deployment statuses. [JSON Schema](../contracts/model-exchange-v1.json).

~~~bash
uv run --no-sync python -m mlops.exchange producer-manifest.json portable-model.json
~~~

Verification enforces the version and SHA-256, accepts only the known numeric artifact contract and grants no publishing authority. A declared remote approval never replaces local gates. Private repositories and their artifacts remain out of the public Cloudflare deployment. The test suite verifies a generated contract fixture and rejects tampered bytes, incompatible schema versions and unsupported serving formats. Verification with the actual producer requires its repository or exported artifacts.
