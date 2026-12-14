# Enterprise MLOps Control Platform

A reproducible ML lifecycle for industrial applications, from a versioned dataset to audited deployment and rollback. The first implemented workload forecasts the US Producer Price Index for Steel Mill Products (WPU1017), using public monthly observations from BLS/FRED.

| Surface | Purpose |
| --- | --- |
| [Public demo](https://enterprise-mlops-control-platform.pages.dev) | Recorded Airflow/MLflow evidence and inference using the exported champion |
| [Verified pre-release](https://github.com/Simo-Mesbahi/enterprise-mlops-control-platform/releases/tag/v0.1.0) | Tagged source and verification workflow |
| [Research and release evidence](evidence/README.md) | Artifacts, measured results, and deployment verification |
| [SteelPricing candidate exchange](docs/STEELPRICING_INTEGRATION.md) | Five verified producer artifacts with Airflow ingestion, MLflow tracking and authenticated preview scoring |
| [Architecture](docs/ARCHITECTURE.md) | Training, serving, evidence, data flow, and scaling boundaries |
| [Roadmap](docs/ROADMAP.md) | Implementation, remaining work, blockers, and verification by phase |
| [Operations](docs/OPERATIONS.md) | Run locally, inspect evidence, authorize release, and restore service |
| [SteelPricing contract](docs/STEELPRICING_INTEGRATION.md) | Versioned exchange manifest and safe portable format |
| [Azure](docs/AZURE_ARCHITECTURE.md) | Terraform declarations and the verification matrix |
| [Benchmarks](docs/BENCHMARKS.md) | Measurement protocol and reproducible evidence |

## Reproduce the lifecycle

Requires Linux, Python 3.12 and uv. Docker and Kubernetes are independent deployment targets.

~~~bash
uv sync --frozen --extra orchestration --extra training --extra test
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MLFLOW_ENABLE_TELEMETRY=false
uv run --no-sync pytest -q
uv run --no-sync python scripts/prove.py \
  --root .runtime/replay --evidence .runtime/evidence \
  --snapshot .runtime/snapshot --commit "$(git rev-parse HEAD)"
~~~

The proof runner creates the target runtime directory once. Each replay uses a fresh directory. It executes the Airflow tasks, records the model versions in MLflow, starts a real HTTP server, exercises approval and routing, injects artifact corruption, confirms recovery and measures loopback inference. Service principals created by the proof runner belong to the isolated local exercise.

The public model and evidence reflect that exercise. SteelPricing publishes five portable candidates. The exchange runs in Airflow, records the candidates in MLflow and serves numerical inference through an explicitly configured authenticated preview. Azure provisioning requires an approved budget and access to a dedicated subscription.

## Data

WPU1017 is attributed to the US Bureau of Labor Statistics and FRED. The public dataset is pinned to one release vintage. See the [dataset card](data/README.md).
