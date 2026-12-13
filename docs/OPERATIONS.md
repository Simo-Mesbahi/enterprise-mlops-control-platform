# Operations

| Environment | Use |
| --- | --- |
| Local | Replay, API, MLflow and optional local monitoring |
| Development | Git branches, unit tests and the local worker preview |
| Staging | Cloudflare Pages preview deployment and CI kind environment |
| Production demo | Cloudflare Pages, immutable edge model and curated evidence |
| Azure lab | Terraform declarations for an approved private deployment |

Generate a hashed principal file before starting FastAPI. The container smoke script provisions a viewer in the local test environment. For administration, provision different long random tokens with reviewer and operator roles. Keep the token values outside the repository. Pass the JSON file with MLOPS_CREDENTIALS_FILE.

~~~bash
MLOPS_ROOT="$PWD/.runtime/replay" MLOPS_CREDENTIALS_FILE="$PWD/.runtime/replay/principals.json" \
  uv run --no-sync uvicorn mlops.api:create_app --factory --host 127.0.0.1 --port 8000
~~~

The local admin UI is at /admin. The operating API controls model transitions. Use /readyz to verify exact model artifacts. Review deployment generation and audit events before executing rollback.
