# Architecture

The control plane uses a modular Python package. Airflow orchestrates bounded jobs. Offline training and evaluation write a content-addressed dataset and a portable model. MLflow tracks experiments and registers model versions. An independent deployment catalog enforces authorization and records decisions. FastAPI serves verified model bytes, without importing the training stack.

The public Cloudflare Pages deployment serves an allowlisted snapshot of run evidence and executes one exported forecast model. It has no connection to control-plane credentials, audit records, registries, training actions or private projects.

## Data flow

~~~mermaid
flowchart LR
  A[Source snapshot] --> B[Airflow DAG]
  B --> C[Versioned dataset]
  C --> D[Train and evaluate]
  D --> E[MLflow]
  D --> F[Verified artifact]
  E --> G[Approval and deployment catalog]
  F --> G
  G --> H[FastAPI]
  H --> I[Prometheus]
  F --> J[Cloudflare Pages demo]
~~~

SQLite and the filesystem support the verified single-host deployment. Registry transitions are transactional. The serving layer can use read-only catalog and artifact volumes with a pinned snapshot. PostgreSQL with an object store and distributed coordination is required before shared, multi-writer production workloads. Cloud infrastructure must be provisioned and tested separately.
