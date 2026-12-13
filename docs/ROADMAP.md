# Roadmap

| Phase | Implemented | Remaining | Blocker | Verification |
| --- | --- | --- | --- | --- |
| 1 · Audit and initialization | Dedicated GitHub repository and Cloudflare Pages project. Architecture and security model. | Supabase organization/project and cloud access audit. | Free project quota and connector capabilities. | Repository, Pages project, architecture. |
| 2 · Data | CSV/JSON/Parquet, incremental SQLite, reproducible snapshot and blocking validation. | Live product datasets, referential integrity across product tables, data retention windows. | SteelPricing data. | Dataset cards, SHA-256, tests. |
| 3 · Airflow and training | Training and monitoring DAGs, chronological Ridge model selection. | Long-running production scheduler, notifications and generalized training. | Production compute and labeled workloads. | Executed DagRuns and logs. |
| 4 · MLflow and approval | MLflow experiments, registry and cards, staged candidates and review gates. | Independent business review and governance for external tasks. | Labeled business data and reviewers. | Run IDs and mutable audit separated from immutable provenance. |
| 5 · Serving and containers | FastAPI, Docker targets, Helm probes, resources and network policy. | Confirm target production cluster, enforce networking and validate HPA under load. | Production target readiness. | API inference, CI Docker/kind jobs, Helm validation. |
| 6 · Monitoring | Prometheus metrics, Evidently reports, feature drift and residual replay. | Running shared Grafana and alerts, segment and delayed-label monitoring. | Live workload. | Replay metrics and dashboards provisioned in compose. |
| 7 · Deployment and retraining | Candidate trained and gated, shadow, canary, promotion and corruption rollback. | Live trigger ingestion, cooldown beyond replay idempotency, multi-node rollout stress tests. | Live workload and production control plane. | Validated local HTTP scenarios. |
| 8 · SteelPricing | Versioned exchange, checksum and feature schema verification. | Test five actual model families and connect producer/consumer. | Producer repository or released artifacts. | Contract fixtures and negative tests. |
| 9 · Azure | Terraform declarations, costs and budget guard. | Cloud plan, Azure ML jobs, ACR push, AKS/App Service deployment and endpoint verification. | Azure subscription, private access, explicit cost approval. | Terraform provider/schema validation scope. |
| 10 · Interface | Public bilingual React UI and bounded edge inference, private role-based control surface. | Central SSO and broader workload views. | Identity and workload contracts. | Playwright and public smoke results. |
| 11 · Hardening and scale | HTTP load tests, role checks and corrupt-artifact recovery. | Multi-node scalability, backup/restore drills, edge metering and dependency failure exercises. | Representative infrastructure. | Test suite, scanner, benchmark. |
| 12 · Publication | Source, evidence, documentation and public demo packaging. | Final acceptance after outstanding mandatory integrations and cloud prerequisites. | Phases 8 and 9 plus production verification. | Repository and deployment evidence. |
