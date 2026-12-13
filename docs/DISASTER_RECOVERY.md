# Disaster recovery

Export a consistent SQLite backup with the SQLite backup API. Preserve the matching artifact tree, model cards, datasets and MLflow backend. Verify their hashes off-host. Rehearse restoring into a fresh environment with new service credentials. Confirm readiness, the expected version, an authenticated prediction and the audit history before switching traffic.

The proof run verifies model-level rollback during artifact corruption. Restoring a complete remote environment and validating recovery time objectives remain separate operations.
