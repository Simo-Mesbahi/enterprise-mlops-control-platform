# Release evidence

| Check | Result | Proof |
| --- | --- | --- |
| Local lifecycle | Two real Airflow training DagRuns, two monitoring DagRuns, two MLflow versions, authenticated inference and rollback | [Replay evidence](release.json) |
| Azure Terraform | Provider initialized and validated in CI | [Workflow](https://github.com/Simo-Mesbahi/enterprise-mlops-control-platform/actions/runs/49155905421) |
| Docker and kind | Container build, authenticated inference, critical image scan, Kubernetes rollout and Helm rollback passed | [Workflow](https://github.com/Simo-Mesbahi/enterprise-mlops-control-platform/actions/runs/49155905421) |
| Browser | Playwright covered the registry, monitoring, real inference, French and mobile | [Workflow](https://github.com/Simo-Mesbahi/enterprise-mlops-control-platform/actions/runs/49155905421) |
| Grafana and Prometheus | Live local scrape, query and dashboard datasource passed | [Monitoring proof](live-monitoring.json) |
| Cloudflare | Preview and production deployed the same model payload. Live inference returned the recorded digest. | [Production demo](https://enterprise-mlops-control-platform.pages.dev) |

The model artifacts link the commit used for training. The tagged release includes subsequent Terraform, Docker and test corrections. The public JSON is a copy of the measured local replay used by the demo.
