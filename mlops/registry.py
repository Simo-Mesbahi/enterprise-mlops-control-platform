from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from .common import json_bytes, require_digest, require_slug, sha256, utc_now, write_atomic
from .contracts import ModelExchange, PortableForecast

SCHEMA = """
CREATE TABLE IF NOT EXISTS models (
    model_id TEXT NOT NULL, version INTEGER NOT NULL, manifest TEXT NOT NULL,
    trained_by TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (model_id, version)
);
CREATE TABLE IF NOT EXISTS routes (
    model_id TEXT PRIMARY KEY, champion INTEGER NOT NULL, previous INTEGER,
    challenger INTEGER, strategy TEXT NOT NULL, canary_pct INTEGER NOT NULL,
    generation INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, occurred_at TEXT NOT NULL, actor TEXT NOT NULL,
    action TEXT NOT NULL, model_id TEXT NOT NULL, version INTEGER NOT NULL, reason TEXT NOT NULL
);
"""


class CatalogError(ValueError):
    """The requested transition is incompatible with the current model state."""


class Catalog:
    def __init__(self, root: Path, *, readonly: bool = False):
        self.root = root
        self.path = root / "catalog.sqlite3"
        self.readonly = readonly
        if not readonly:
            root.mkdir(parents=True, exist_ok=True)
            with self.connect() as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.executescript(SCHEMA)

    @contextmanager
    def connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        if write and self.readonly:
            raise CatalogError("Catalog is configured read-only")
        mode = "ro" if self.readonly else "rwc"
        connection = sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            if write:
                connection.execute("BEGIN IMMEDIATE")
            with connection:
                yield connection
        finally:
            connection.close()

    def artifact_path(self, digest: str) -> Path:
        return self.root / "artifacts" / (require_digest(digest) + ".json")

    def verify_artifact(self, manifest: ModelExchange) -> PortableForecast:
        path = self.artifact_path(manifest.artifact_sha256)
        if path.stat().st_size > 24_000:
            raise CatalogError("Artifact exceeds size policy")
        return parse_artifact(path.read_bytes(), manifest)

    def register(
        self, manifest: ModelExchange, artifact: bytes, trained_by: str, *, evaluated: bool
    ) -> None:
        parse_artifact(artifact, manifest)
        require_slug(trained_by)
        state = "validated" if evaluated else "rejected"
        with self.connect(write=True) as db:
            prior = db.execute(
                "SELECT manifest, trained_by, state FROM models WHERE model_id=? AND version=?",
                (manifest.model_id, manifest.model_version),
            ).fetchone()
            encoded = json_bytes(manifest.model_dump(mode="json")).decode()
            if prior:
                if prior["manifest"] != encoded or prior["trained_by"] != trained_by:
                    raise CatalogError("Model version already exists with different provenance")
                return
            write_atomic(self.artifact_path(manifest.artifact_sha256), artifact)
            db.execute(
                "INSERT INTO models VALUES (?,?,?,?,?,?)",
                (manifest.model_id, manifest.model_version, encoded, trained_by, state, utc_now()),
            )
            self.audit_event(
                db,
                trained_by,
                state,
                manifest.model_id,
                manifest.model_version,
                "offline evaluation",
            )

    def approve(self, model_id: str, version: int, actor: str, reason: str) -> None:
        require_slug(actor)
        with self.connect(write=True) as db:
            version_row = self.version_row(db, model_id, version)
            if version_row["state"] != "validated":
                raise CatalogError("Version has not passed independent evaluation")
            if version_row["trained_by"] == actor:
                raise CatalogError("The training principal cannot approve its own model")
            self.verify_artifact(ModelExchange.model_validate_json(version_row["manifest"]))
            db.execute(
                "UPDATE models SET state='approved' WHERE model_id=? AND version=?",
                (model_id, version),
            )
            self.audit_event(db, actor, "approve", model_id, version, reason)

    def publish(
        self,
        model_id: str,
        version: int,
        actor: str,
        reason: str,
        strategy: Literal["direct", "shadow", "canary"],
        percent: int = 0,
    ) -> None:
        if strategy not in ("direct", "shadow", "canary"):
            raise CatalogError("Unknown deployment strategy")
        if (strategy == "canary" and not 1 <= percent <= 50) or (strategy != "canary" and percent):
            raise CatalogError("Canary traffic must be between 1 and 50 percent")
        require_slug(actor)
        with self.connect(write=True) as db:
            version_row = self.version_row(db, model_id, version)
            if version_row["state"] != "approved":
                raise CatalogError("Only independently approved versions may be deployed")
            self.verify_artifact(ModelExchange.model_validate_json(version_row["manifest"]))
            current = db.execute("SELECT * FROM routes WHERE model_id=?", (model_id,)).fetchone()
            if current is None and strategy != "direct":
                raise CatalogError("A champion is required for shadow or canary")
            if current and current["champion"] == version:
                raise CatalogError("The requested version is already champion")
            if current and strategy != "direct" and current["challenger"] not in (None, version):
                raise CatalogError(
                    "Remove or promote the active challenger before changing versions"
                )
            generation = current["generation"] + 1 if current else 1
            if strategy == "direct":
                champion = version
                previous = current["champion"] if current else None
                challenger = None
            else:
                champion = current["champion"]
                previous = current["previous"]
                challenger = version
            db.execute(
                "INSERT OR REPLACE INTO routes VALUES (?,?,?,?,?,?,?)",
                (model_id, champion, previous, challenger, strategy, percent, generation),
            )
            self.audit_event(db, actor, strategy, model_id, version, reason)

    def rollback(self, model_id: str, expected_generation: int, actor: str, reason: str) -> None:
        require_slug(actor)
        with self.connect(write=True) as db:
            current = db.execute("SELECT * FROM routes WHERE model_id=?", (model_id,)).fetchone()
            if not current or current["generation"] != expected_generation:
                raise CatalogError("Deployment generation changed")
            if current["challenger"]:
                champion, removed = current["champion"], current["challenger"]
                previous = current["previous"]
            elif current["previous"]:
                champion, removed = current["previous"], current["champion"]
                previous = None
            else:
                raise CatalogError("No previous route to restore")
            row = self.version_row(db, model_id, champion)
            self.verify_artifact(ModelExchange.model_validate_json(row["manifest"]))
            db.execute(
                "UPDATE routes SET champion=?, previous=?, challenger=NULL, strategy='direct', "
                "canary_pct=0, generation=generation+1 WHERE model_id=?",
                (champion, previous, model_id),
            )
            self.audit_event(db, actor, "rollback", model_id, removed, reason)

    def archive(self, model_id: str, version: int, actor: str, reason: str) -> None:
        require_slug(actor)
        with self.connect(write=True) as db:
            row = self.version_row(db, model_id, version)
            if row["state"] == "archived":
                raise CatalogError("Version is already archived")
            active = db.execute(
                "SELECT 1 FROM routes WHERE model_id=? AND ? IN (champion, challenger, previous)",
                (model_id, version),
            ).fetchone()
            if active:
                raise CatalogError("Remove the live or rollback dependency before archiving")
            db.execute(
                "UPDATE models SET state='archived' WHERE model_id=? AND version=?",
                (model_id, version),
            )
            self.audit_event(db, actor, "archive", model_id, version, reason)

    def route(
        self, model_id: str, request_id: str, explicit: int | None = None
    ) -> tuple[ModelExchange, ModelExchange | None, int]:
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM routes WHERE model_id=?", (model_id,)).fetchone()
            if row is None:
                raise CatalogError("No approved deployment")
            version = row["champion"]
            shadow = None
            if explicit is not None:
                version = explicit
            elif row["strategy"] == "canary":
                bucket = int(hashlib.sha256(request_id.encode()).hexdigest()[:8], 16) % 100
                if bucket < row["canary_pct"]:
                    version = row["challenger"]
            elif row["strategy"] == "shadow":
                shadow = ModelExchange.model_validate_json(
                    self.version_row(db, model_id, row["challenger"])["manifest"]
                )
            selected = self.version_row(db, model_id, version)
            if selected["state"] != "approved":
                raise CatalogError("Requested version is unavailable")
            return (
                ModelExchange.model_validate_json(selected["manifest"]),
                shadow,
                row["generation"],
            )

    def routes(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM routes ORDER BY model_id")]

    def versions(self) -> list[dict[str, Any]]:
        import json

        with self.connect() as db:
            rows = db.execute(
                "SELECT manifest, state FROM models ORDER BY model_id,version DESC LIMIT 200"
            )
            return [
                {"manifest": json.loads(row["manifest"]), "state": row["state"]} for row in rows
            ]

    def audit(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [
                dict(row)
                for row in db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
            ]

    @staticmethod
    def version_row(db: sqlite3.Connection, model_id: str, version: int) -> sqlite3.Row:
        row = db.execute(
            "SELECT * FROM models WHERE model_id=? AND version=?", (model_id, version)
        ).fetchone()
        if row is None:
            raise CatalogError("Unknown model version")
        return row

    @staticmethod
    def audit_event(
        db: sqlite3.Connection, actor: str, action: str, model_id: str, version: int, reason: str
    ) -> None:
        reason = reason.strip()
        if not 3 <= len(reason) <= 500:
            raise CatalogError("A decision reason between 3 and 500 characters is required")
        db.execute(
            "INSERT INTO audit (occurred_at,actor,action,model_id,version,reason) VALUES (?,?,?,?,?,?)",
            (utc_now(), actor, action, model_id, version, reason),
        )


@lru_cache(maxsize=32)
def verified_model(raw: bytes, expected_hash: str) -> PortableForecast:
    if len(raw) > 24_000 or sha256(raw) != expected_hash:
        raise CatalogError("Artifact digest mismatch or size limit exceeded")
    return PortableForecast.model_validate_json(raw)


def parse_artifact(raw: bytes, manifest: ModelExchange) -> PortableForecast:
    if manifest.task != "forecasting" or manifest.artifact_format != "portable-ridge-forecast/1":
        raise CatalogError("This serving adapter does not support the declared task or artifact")
    model = verified_model(raw, manifest.artifact_sha256)
    if manifest.feature_schema_version != model.feature_schema_version:
        raise CatalogError("Feature version mismatch")
    if max(map(abs, (*model.coefficients, model.intercept))) > 10:
        raise CatalogError("Coefficient safety bound exceeded")
    return model
