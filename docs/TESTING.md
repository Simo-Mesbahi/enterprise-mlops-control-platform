# Verification

| Layer | Reproduction |
| --- | --- |
| Python | Ruff, mypy, and pytest with locked dependencies |
| Integration | Run scripts/prove.py and inspect release JSON, DagRun logs, MLflow and Prometheus exposition |
| Containers | Build the serving Docker target and run scripts/container_smoke.py against it |
| Kubernetes | Use a disposable kind cluster, then run scripts/verify_kubernetes.sh against the loaded image |
| Azure | Run Terraform init with the backend disabled and validate under infra/azure |
| Frontend | Build with npm and run Playwright against the packaged worker |
| Dependency security | pip-audit, npm audit and Trivy in the verification workflow |

Evidence records execution mode. Helm lint/schema checks, in-cluster serving and an Azure deployment are three separate verification steps.
