# Security

The public edge serves only allowlisted files, a health check and single-record forecasting with a 2 KiB body limit. There are no training, registry, approval or admin routes on the public edge. The private control API requires bearer principals and a credential file containing SHA-256 hashes of high-entropy tokens. Calls are rate-limited per principal in a single process. Use platform identity and distributed admission controls before a shared production deployment.

Model loading accepts size-bounded numeric JSON and verifies the digest before inference. No dynamic code or pickle is loaded. Treat new producer artifacts as untrusted until their provenance and evaluation are reviewed. Keep Airflow, MLflow, Prometheus and Grafana behind access controls. Local compose binds their published ports to loopback.

FastAPI records no raw prediction inputs in its decision audit. Do not copy secret files, private records, working databases, deployment credentials or remote tracking URLs into public evidence.
