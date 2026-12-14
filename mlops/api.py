import hashlib
import hmac
import os
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.process_collector import ProcessCollector
from pydantic import Field, PositiveInt, ValidationError
from starlette.responses import FileResponse, JSONResponse

from .common import config_root, read_json, require_slug
from .contracts import Contract, ModelId, PredictRequest
from .registry import Catalog, CatalogError
from .steelpricing import SteelInput
from .steelpricing import score as score_steelpricing
from .steelpricing import verify_bundle as verify_steelpricing_bundle

ROLES = {"viewer", "reviewer", "operator", "administrator", "monitor"}
MAX_REQUEST_BYTES = 32_768
MAX_BODY_SECONDS = 5
ROUTE_CONCURRENCY = 16


@dataclass(frozen=True)
class Principal:
    identity: str
    role: str


class Decision(Contract):
    version: PositiveInt
    reason: str = Field(min_length=3, max_length=500)


class Deployment(Decision):
    strategy: Literal["direct", "shadow", "canary"]
    percent: int = Field(default=0, ge=0, le=50)


class Rollback(Contract):
    expected_generation: PositiveInt
    reason: str = Field(min_length=3, max_length=500)


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        import asyncio

        body = bytearray()
        try:
            async with asyncio.timeout(MAX_BODY_SECONDS):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    body.extend(message.get("body", b""))
                    if len(body) > MAX_REQUEST_BYTES:
                        await JSONResponse({"detail": "Payload exceeds server policy"}, 413)(
                            scope, receive, send
                        )
                        return
                    if not message.get("more_body"):
                        break
        except TimeoutError:
            await JSONResponse({"detail": "Request body timed out"}, 408)(scope, receive, send)
            return
        delivered = False

        async def message_once():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, message_once, send)


def create_app(root: Path | None = None, credentials: Path | None = None) -> FastAPI:
    root = (root or config_root()).resolve()
    store = Catalog(root, readonly=os.getenv("MLOPS_READONLY") == "1")
    tokens: list[tuple[bytes, Principal]] = []
    requests_per_min = int(os.getenv("MLOPS_REQUESTS_PER_MIN", "600"))
    if not 1 <= requests_per_min <= 200_000:
        raise ValueError("Invalid inference rate limit")
    budgets: dict[str, tuple[int, int]] = {}
    rate_lock = threading.Lock()
    admission = threading.BoundedSemaphore(ROUTE_CONCURRENCY)
    metrics = CollectorRegistry()
    ProcessCollector(registry=metrics)
    predictions = Counter(
        "mlops_predictions_total", "Served prediction rows", ["route"], registry=metrics
    )
    failures = Counter(
        "mlops_inference_errors_total", "Inference failures", ["cause"], registry=metrics
    )
    latency = Histogram(
        "mlops_inference_seconds",
        "Wall time for catalog lookup and bounded inference",
        buckets=(0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 1),
        registry=metrics,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        configured = credentials or os.getenv("MLOPS_CREDENTIALS_FILE")
        if not configured:
            raise RuntimeError("MLOPS_CREDENTIALS_FILE must be configured")
        data = read_json(Path(configured))
        if not isinstance(data, dict) or not 1 <= len(data) <= 100:
            raise RuntimeError("Expected between one and 100 service principals")
        loaded: list[tuple[bytes, Principal]] = []
        for identity, entry in data.items():
            token_hash = bytes.fromhex(entry["sha256"])
            if len(token_hash) != 32 or entry["role"] not in ROLES:
                raise RuntimeError("Invalid principal configuration")
            if any(hmac.compare_digest(token_hash, value) for value, _ in loaded):
                raise RuntimeError(
                    "Shared credential hashes do not identify an individual principal"
                )
            loaded.append((token_hash, Principal(require_slug(identity), entry["role"])))
        tokens[:] = loaded
        try:
            yield
        finally:
            tokens.clear()

    app = FastAPI(title="Enterprise MLOps Control Platform", version="0.1.0", lifespan=lifespan)
    app.add_middleware(BodyLimit)
    auth = HTTPBearer(auto_error=False)

    def principal(
        credential: Annotated[HTTPAuthorizationCredentials | None, Depends(auth)],
    ) -> Principal:
        if not credential or not 32 <= len(credential.credentials) <= 128:
            raise HTTPException(
                401, "Valid bearer credentials required", headers={"WWW-Authenticate": "Bearer"}
            )
        digest = hashlib.sha256(credential.credentials.encode()).digest()
        match = None
        for expected, entry in tokens:
            if hmac.compare_digest(digest, expected):
                match = entry
        if not match:
            raise HTTPException(
                401, "Valid bearer credentials required", headers={"WWW-Authenticate": "Bearer"}
            )
        return match

    def restrict(*roles: str):
        def permitted(caller: Annotated[Principal, Depends(principal)]) -> Principal:
            if caller.role not in roles:
                raise HTTPException(403, "Role cannot perform this action")
            return caller

        return permitted

    def enforce_budget(caller: Principal, rows: int) -> None:
        minute = int(time.monotonic() / 60)
        with rate_lock:
            window, used = budgets.get(caller.identity, (minute, 0))
            used = used if window == minute else 0
            if used + rows > requests_per_min:
                failures.labels("rate_limit").inc()
                raise HTTPException(
                    429, "Prediction budget exhausted", headers={"Retry-After": "60"}
                )
            budgets[caller.identity] = (minute, used + rows)

    steelpricing_path = os.getenv("MLOPS_STEELPRICING_BUNDLE")
    if steelpricing_path:
        _, steelpricing_candidates = verify_steelpricing_bundle(
            Path(steelpricing_path), os.environ["MLOPS_STEELPRICING_SHA256"]
        )

        @app.post("/v1/candidates/steelpricing/{model_id}/predict")
        def predict_steelpricing(
            model_id: ModelId,
            body: SteelInput,
            caller: Annotated[
                Principal, Depends(restrict("reviewer", "operator", "administrator"))
            ],
        ):
            enforce_budget(caller, 1)
            candidate = steelpricing_candidates.get(model_id)
            if candidate is None:
                raise HTTPException(404, "Candidate not found")
            if not admission.acquire(blocking=False):
                raise HTTPException(503, "Prediction capacity reached")
            try:
                with latency.time():
                    result = score_steelpricing(candidate, body.values)
                predictions.labels("steelpricing_candidate").inc()
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            finally:
                admission.release()
            manifest = candidate.entry.manifest
            return {
                "model_id": model_id,
                "model_version": manifest.model_version,
                "artifact_sha256": manifest.artifact_sha256,
                "approval_status": manifest.approval_status,
                "result": result,
            }

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    if not store.readonly:
        admin_directory = Path(__file__).with_name("admin")

        @app.get("/admin", include_in_schema=False)
        def admin_home():
            return FileResponse(
                admin_directory / "index.html",
                headers={
                    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'",
                },
            )

        @app.get("/admin/{asset}", include_in_schema=False)
        def admin_asset(asset: Literal["app.js", "style.css"]):
            return FileResponse(admin_directory / asset)

    @app.get("/healthz")
    def health():
        return {"status": "available"}

    @app.get("/readyz")
    def ready():
        try:
            routes = store.routes()
            if not routes:
                raise CatalogError("No active route")
            for route in routes:
                manifest, shadow, _ = store.route(route["model_id"], "", route["champion"])
                store.verify_artifact(manifest)
                if shadow:
                    store.verify_artifact(shadow)
        except (CatalogError, OSError, ValidationError, ValueError, sqlite3.Error):
            return JSONResponse({"status": "unavailable"}, 503)
        return {"status": "available"}

    @app.get("/metrics", include_in_schema=False)
    def export_metrics(_: Annotated[Principal, Depends(restrict("monitor", "administrator"))]):
        return Response(generate_latest(metrics), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.get("/v1/models")
    def list_models(_: Annotated[Principal, Depends(principal)]):
        return {"versions": store.versions(), "routes": store.routes()}

    @app.get("/v1/audit")
    def events(_: Annotated[Principal, Depends(restrict("reviewer", "operator", "administrator"))]):
        return {"events": store.audit()}

    @app.post("/v1/models/{model_id}/predict")
    def predict(
        model_id: ModelId, body: PredictRequest, caller: Annotated[Principal, Depends(principal)]
    ):
        if body.version is not None and caller.role not in {"operator", "administrator"}:
            raise HTTPException(403, "Explicit version selection requires operator access")
        enforce_budget(caller, len(body.observations))
        if not admission.acquire(blocking=False):
            failures.labels("concurrency").inc()
            raise HTTPException(503, "Prediction capacity reached", headers={"Retry-After": "1"})
        request_id = str(uuid4())
        try:
            with latency.time():
                manifest, shadow, generation = store.route(model_id, request_id, body.version)
                model = store.verify_artifact(manifest)
                result = [
                    {"month": entry.next_month().isoformat(), "forecast": model.predict(entry)}
                    for entry in body.observations
                ]
                if shadow:
                    try:
                        shadow_model = store.verify_artifact(shadow)
                        for entry in body.observations:
                            shadow_model.predict(entry)
                        predictions.labels("shadow").inc(len(body.observations))
                    except (CatalogError, ValidationError, OSError, ValueError):
                        failures.labels("shadow").inc()
                predictions.labels("served").inc(len(body.observations))
        except CatalogError as exc:
            failures.labels("catalog").inc()
            if str(exc) in {
                "Unknown model version",
                "No approved deployment",
                "Requested version is unavailable",
            }:
                raise HTTPException(404, "Requested model is unavailable") from exc
            raise HTTPException(503, "Model artifact unavailable") from exc
        except (OSError, ValidationError, ValueError) as exc:
            failures.labels("artifact").inc()
            raise HTTPException(503, "Model artifact unavailable") from exc
        finally:
            admission.release()
        return {
            "request_id": request_id,
            "model_id": manifest.model_id,
            "model_version": manifest.model_version,
            "artifact_sha256": manifest.artifact_sha256,
            "deployment_generation": generation,
            "predictions": result,
        }

    def transition(action, *args, **kwargs):
        try:
            action(*args, **kwargs)
        except (CatalogError, OSError, ValidationError, ValueError) as exc:
            raise HTTPException(
                409, "Transition rejected by model policy or artifact verification"
            ) from exc
        return {"status": "recorded"}

    @app.post("/v1/models/{model_id}/approve")
    def approve(
        model_id: ModelId,
        decision: Decision,
        caller: Annotated[Principal, Depends(restrict("reviewer"))],
    ):
        return transition(
            store.approve, model_id, decision.version, caller.identity, decision.reason
        )

    @app.post("/v1/models/{model_id}/deploy")
    def deploy(
        model_id: ModelId,
        decision: Deployment,
        caller: Annotated[Principal, Depends(restrict("operator", "administrator"))],
    ):
        return transition(
            store.publish,
            model_id,
            decision.version,
            caller.identity,
            decision.reason,
            decision.strategy,
            decision.percent,
        )

    @app.post("/v1/models/{model_id}/archive")
    def archive(
        model_id: ModelId,
        decision: Decision,
        caller: Annotated[Principal, Depends(restrict("operator", "administrator"))],
    ):
        return transition(
            store.archive, model_id, decision.version, caller.identity, decision.reason
        )

    @app.post("/v1/models/{model_id}/rollback")
    def rollback(
        model_id: ModelId,
        decision: Rollback,
        caller: Annotated[Principal, Depends(restrict("operator", "administrator"))],
    ):
        return transition(
            store.rollback, model_id, decision.expected_generation, caller.identity, decision.reason
        )

    return app
