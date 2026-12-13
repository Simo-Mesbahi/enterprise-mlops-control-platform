"""Execute a complete reproducible local release and publish allowlisted evidence files."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import platform
import secrets
import socket
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from statistics import median

import httpx
import psutil

from mlops.common import COMMIT, read_json, sha256, utc_now, write_atomic, write_json
from mlops.contracts import FORECAST_MODEL, ForecastInput
from mlops.registry import Catalog
from mlops.training import clients, job_dir, sync_aliases

REPO = Path(__file__).resolve().parents[1]
ROLES = {
    "replay-viewer": "viewer",
    "replay-reviewer": "reviewer",
    "replay-operator": "operator",
    "replay-monitor": "monitor",
}
LOAD = ((1, 200), (4, 400), (12, 600))
PERFORMANCE_TARGETS = {"p95_ms": 200, "max_error_rate": 0.01}
BASE = f"/v1/models/{FORECAST_MODEL}"


def package_versions(*packages):
    return {package: importlib.metadata.version(package) for package in packages}


def generate_credentials(path: Path) -> dict[str, dict[str, str]]:
    tokens = {name: secrets.token_urlsafe(36) for name in ROLES}
    write_json(
        path,
        {
            name: {"role": ROLES[name], "sha256": sha256(token.encode())}
            for name, token in tokens.items()
        },
    )
    return {ROLES[name]: {"Authorization": f"Bearer {token}"} for name, token in tokens.items()}


def wait_for_service(client: httpx.Client, process, expected_path: str) -> None:
    for _ in range(120):
        if process.poll() is not None:
            raise RuntimeError(f"Service exited with status {process.returncode}")
        try:
            if client.get(expected_path).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.10)
    raise RuntimeError("Service did not reach its health endpoint")


@contextmanager
def serve(root: Path, credentials: Path):
    with socket.socket() as resource:
        resource.bind(("127.0.0.1", 0))
        port = resource.getsockname()[1]
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "mlops.api:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-access-log",
        "--limit-concurrency",
        "64",
    ]
    with (root / "api.log").open("w") as log:
        process = subprocess.Popen(
            command,
            cwd=REPO,
            stdout=log,
            stderr=subprocess.STDOUT,
            env={
                **os.environ,
                "MLOPS_ROOT": str(root),
                "MLOPS_CREDENTIALS_FILE": str(credentials),
                "MLOPS_REQUESTS_PER_MIN": "15000",
            },
        )
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            timeout=5,
            limits=httpx.Limits(max_connections=30, max_keepalive_connections=24),
            trust_env=False,
        ) as client:
            try:
                wait_for_service(client, process, "/healthz")
                yield client, psutil.Process(process.pid), port
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


def airflow(root: Path, command: list[str], log_tag: str, *, fail: bool = False) -> dict:
    environment = {
        **os.environ,
        "AIRFLOW_HOME": str(root / "airflow"),
        "AIRFLOW__CORE__DAGS_FOLDER": str(REPO / "dags"),
        "AIRFLOW__CORE__LOAD_EXAMPLES": "False",
        "AIRFLOW__TELEMETRY__ENABLE_TELEMETRY": "False",
        "AIRFLOW__LOGGING__COLORED_CONSOLE_LOG": "False",
        "MLOPS_ROOT": str(root),
        "MLOPS_SOURCE": str(REPO / "data" / "WPU1017.csv"),
        "MLFLOW_ENABLE_TELEMETRY": "false",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
    }
    environment.pop("MLFLOW_TRACKING_URI", None)
    log = root / f"airflow-{log_tag}.log"
    start = time.perf_counter()
    with log.open("w") as stream:
        result = subprocess.run(
            [str(Path(sys.executable).with_name("airflow")), *command],
            cwd=REPO,
            env=environment,
            timeout=360,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
    raw = log.read_text()
    if fail:
        if result.returncode == 0 and "state=failed" not in raw:
            raise RuntimeError(f"Expected a failed Airflow run: {log}")
    elif result.returncode or "state=failed" in raw or "Task failed with exception" in raw:
        raise RuntimeError(f"Airflow execution failed: {log}\n{raw[-2000:]}")
    if log_tag == "import" and "No data found" not in raw and not raw.strip().startswith("[]"):
        raise RuntimeError(f"Airflow reported import errors: {log}")
    states = []
    for line in raw.splitlines():
        # Keep the orchestrator's task and run state lines, and omit process paths and stack traces.
        if "Marking task as" in line or "DagRun Finished" in line:
            states.append(line[:1000])
    return {
        "log": log.name,
        "sha256": sha256(log.read_bytes()),
        "duration_seconds": time.perf_counter() - start,
        "state": "expected_failure" if fail else "success",
        "state_lines": states[-16:],
    }


def dag_run(root: Path, dag_id: str, parameters: dict, log_tag: str) -> dict:
    return airflow(
        root,
        [
            "dags",
            "test",
            "-f",
            str(REPO / "dags" / "lifecycle.py"),
            dag_id,
            "-c",
            json.dumps(parameters),
        ],
        log_tag,
    )


def require_status(response: httpx.Response, status: int) -> dict:
    if response.status_code != status:
        raise RuntimeError(
            f"{response.request.method} {response.request.url.path}: expected {status}, received {response.status_code}"
        )
    return response.json()


def decide(
    client: httpx.Client, version: int, role_headers: dict, *, action: str, **extra
) -> float:
    stage = "reviewer" if action == "approve" else "operator"
    started = time.perf_counter()
    require_status(
        client.post(
            f"{BASE}/{action}",
            json={"version": version, "reason": "Controlled local release validation", **extra},
            headers=role_headers[stage],
        ),
        200,
    )
    return (time.perf_counter() - started) * 1000


def load_benchmark(client, process, headers, observation) -> list:
    def call():
        start = time.perf_counter_ns()
        try:
            result = client.post(
                f"{BASE}/predict", json={"observations": [observation]}, headers=headers
            )
            success = result.status_code == 200
        except httpx.HTTPError:
            success = False
        return (time.perf_counter_ns() - start) / 1e6, success

    for _ in range(30):
        if not call()[1]:
            raise RuntimeError("Warm-up prediction failed")
    scenarios = []
    for concurrency, count in LOAD:
        started, before = time.perf_counter(), process.cpu_times()
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            outcomes = list(executor.map(lambda _: call(), range(count)))
        elapsed = time.perf_counter() - started
        after = process.cpu_times()
        timings = sorted(duration for duration, success in outcomes if success)
        if not timings:
            raise RuntimeError("No successful inference samples")
        errors = count - len(timings)
        p95 = timings[min(len(timings) - 1, int(0.95 * len(timings)))]
        scenarios.append(
            {
                "concurrency": concurrency,
                "requests": count,
                "errors": errors,
                "p50_ms": median(timings),
                "p95_ms": p95,
                "p99_ms": timings[min(len(timings) - 1, int(0.99 * len(timings)))],
                "requests_per_second": len(timings) / elapsed,
                "process_cpu_core_percent": 100
                * (after.user + after.system - before.user - before.system)
                / elapsed,
                "process_rss_mib_at_end": process.memory_info().rss / 1024**2,
                "within_targets": p95 <= PERFORMANCE_TARGETS["p95_ms"]
                and errors / count <= PERFORMANCE_TARGETS["max_error_rate"],
            }
        )
    return scenarios


def collect_model(root, phase, commit):
    work = job_dir(root, phase, commit)
    return {
        **read_json(work / "registered.json"),
        "quality": read_json(work / "data-quality.json"),
        "evaluation": read_json(work / "evaluation.json"),
        "training": {
            key: value for key, value in read_json(work / "fit.json").items() if key != "artifact"
        },
        "model_card": read_json(work / "model-card.json"),
    }


def export_serving_snapshot(root: Path, export: Path, manifest, public_export: Path) -> None:
    export.mkdir(exist_ok=True, parents=True)
    file = export / "catalog.sqlite3"
    catalog = Catalog(root)
    with catalog.connect() as original:
        target = sqlite3.connect(file)
        try:
            original.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            target.execute("PRAGMA integrity_check").fetchone()
        finally:
            target.close()
    # Export both approved versions for container and local Kubernetes deployment exercises.
    for version in catalog.versions():
        digest = version["manifest"]["artifact_sha256"]
        write_atomic(
            export / "artifacts" / f"{digest}.json", catalog.artifact_path(digest).read_bytes()
        )
    raw_model = catalog.artifact_path(manifest.artifact_sha256).read_bytes()
    write_atomic(public_export / "portable-forecast.json", raw_model)


def execute(root: Path, public_export: Path, deployment_export: Path, commit: str):
    checks = [
        airflow(root, ["db", "migrate"], "init"),
        airflow(root, ["dags", "list-import-errors", "--local"], "import"),
    ]
    checks.append(
        dag_run(root, "mlops_train_forecast", {"phase": "initial", "commit": commit}, "initial")
    )
    initial = collect_model(root, "initial", commit)
    first, observation = (
        initial["manifest"]["model_version"],
        initial["evaluation"]["forecast_example"],
    )
    credentials = root / "principals.json"
    role_headers = generate_credentials(credentials)
    with serve(root, credentials) as (client, process, _):
        require_status(client.get("/readyz"), 503)
        body = {"observations": [observation]}
        require_status(client.post(f"{BASE}/predict", json=body), 401)
        require_status(
            client.post(
                f"{BASE}/deploy",
                json={"version": first, "strategy": "direct", "reason": "Pre-approval test"},
                headers=role_headers["operator"],
            ),
            409,
        )
        require_status(
            client.post(
                f"{BASE}/approve",
                json={"version": first, "reason": "Viewer cannot approve"},
                headers=role_headers["viewer"],
            ),
            403,
        )
        require_status(
            client.post(f"{BASE}/predict", content=b" " * 33000, headers=role_headers["viewer"]),
            413,
        )
        decide(client, first, role_headers, action="approve")
        initial_deploy_ms = decide(client, first, role_headers, action="deploy", strategy="direct")
        require_status(client.get("/readyz"), 200)
        served = require_status(
            client.post(f"{BASE}/predict", json=body, headers=role_headers["viewer"]), 200
        )
        assert served["model_version"] == first
        require_status(
            client.post(
                f"{BASE}/predict", json={**body, "version": first}, headers=role_headers["viewer"]
            ),
            403,
        )
        require_status(
            client.post(
                f"{BASE}/predict",
                json={"observations": [{**observation, "unknown": 1}]},
                headers=role_headers["viewer"],
            ),
            422,
        )
        sync_aliases(root)

        checks.append(
            dag_run(root, "mlops_monitor_forecast", {"scenario": "injected_replay"}, "drift")
        )
        drift = read_json(root / "monitoring" / "injected_shift_replay.json")
        assert drift["feature_drift_detected"]
        checks.append(
            dag_run(
                root,
                "mlops_train_forecast",
                {"phase": "retrain", "commit": commit, "trigger": "drift_replay"},
                "retrain",
            )
        )
        challenger = collect_model(root, "retrain", commit)
        second = challenger["manifest"]["model_version"]
        assert first != second and Catalog(root).routes()[0]["champion"] == first
        decide(client, second, role_headers, action="approve")
        decide(client, second, role_headers, action="deploy", strategy="shadow")
        sync_aliases(root)
        result = require_status(
            client.post(f"{BASE}/predict", json=body, headers=role_headers["viewer"]), 200
        )
        assert result["model_version"] == first
        decide(client, second, role_headers, action="deploy", strategy="canary", percent=25)
        distribution: dict[int, int] = {}
        for _ in range(80):
            version = require_status(
                client.post(f"{BASE}/predict", json=body, headers=role_headers["viewer"]), 200
            )["model_version"]
            distribution[version] = distribution.get(version, 0) + 1
        assert set(distribution) == {first, second}
        challenger_deploy_ms = decide(
            client, second, role_headers, action="deploy", strategy="direct"
        )
        routes = Catalog(root).routes()
        assert routes[0]["champion"] == second
        failed_digest = challenger["manifest"]["artifact_sha256"]
        path = Catalog(root).artifact_path(failed_digest)
        original = path.read_bytes()
        try:
            write_atomic(path, b'{"corrupted":true}')
            require_status(client.get("/readyz"), 503)
            require_status(
                client.post(f"{BASE}/predict", json=body, headers=role_headers["viewer"]), 503
            )
            start = time.perf_counter()
            require_status(
                client.post(
                    f"{BASE}/rollback",
                    json={
                        "expected_generation": routes[0]["generation"],
                        "reason": "Corruption recovery exercise",
                    },
                    headers=role_headers["operator"],
                ),
                200,
            )
            rollback_ms = (time.perf_counter() - start) * 1000
            require_status(client.get("/readyz"), 200)
            recovered = require_status(
                client.post(f"{BASE}/predict", json=body, headers=role_headers["viewer"]), 200
            )
            assert recovered["model_version"] == first
        finally:
            write_atomic(path, original)
        sync_aliases(root)
        checks.append(
            dag_run(
                root,
                "mlops_monitor_forecast",
                {
                    "scenario": "historical",
                    "dataset_version": challenger["manifest"]["dataset_version"],
                },
                "historical",
            )
        )
        historical = read_json(root / "monitoring" / "historical_window.json")
        benchmark = load_benchmark(client, process, role_headers["viewer"], observation)
        assert client.get("/metrics").status_code == 401
        metrics_response = client.get("/metrics", headers=role_headers["monitor"])
        metrics_response.raise_for_status()
        assert 'mlops_predictions_total{route="shadow"}' in metrics_response.text
        assert "process_resident_memory_bytes" in metrics_response.text
        write_atomic(public_export / "prometheus.txt", metrics_response.text.encode())
    catalog = Catalog(root)
    active, _, generation = catalog.route(FORECAST_MODEL, "")
    assert (
        int(clients(root).get_model_version_by_alias(FORECAST_MODEL, "champion").version) == first
    )
    mlflow_run = clients(root).get_run(active.mlflow_run_id)
    assert mlflow_run.info.status == "FINISHED"
    assert (
        catalog.verify_artifact(active).predict(ForecastInput.model_validate(observation))
        == recovered["predictions"][0]["forecast"]
    )
    export_serving_snapshot(root, deployment_export, active, public_export)
    report = {
        "schema_version": "1.0",
        "generated_at": utc_now(),
        "git_commit": commit,
        "source": "BLS / FRED WPU1017",
        "airflow_mode": "local DagRun test runner",
        "airflow_checks": checks,
        "models": [initial, challenger],
        "route": {
            "model_id": active.model_id,
            "champion": active.model_version,
            "generation": generation,
            "artifact_sha256": active.artifact_sha256,
        },
        "deployment": {
            "initial_ms": initial_deploy_ms,
            "challenger_ms": challenger_deploy_ms,
            "rollback_ms": rollback_ms,
            "canary_percent": 25,
            "canary_distribution": {str(key): value for key, value in distribution.items()},
            "rollback_verified": True,
            "shadow_verified": True,
            "decisions": [
                {
                    key: value
                    for key, value in event.items()
                    if key in {"occurred_at", "action", "model_id", "version"}
                }
                for event in reversed(catalog.audit())
            ],
        },
        "monitoring": {"injected_replay": drift, "historical": historical},
        "benchmark": {
            "kind": "loopback FastAPI HTTP",
            "targets": PERFORMANCE_TARGETS,
            "scenarios": benchmark,
            "cpu_logical_visible": os.cpu_count(),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "available_ram_mib": psutil.virtual_memory().total / 1024**2,
        },
        "services": package_versions(
            "apache-airflow", "mlflow", "fastapi", "scikit-learn", "prometheus-client", "evidently"
        ),
    }
    write_json(public_export / "release.json", report)
    for name in ("injected_shift_replay", "historical_window"):
        write_atomic(
            public_export / f"evidently-{name}.html",
            (root / "monitoring" / f"{name}.html").read_bytes(),
        )
    print(
        json.dumps(
            {
                "versions": [first, second],
                "champion": first,
                "staging": benchmark,
                "evidence_directory": str(public_export),
            },
            indent=2,
        )
    )
    if not all(scenario["within_targets"] for scenario in benchmark):
        raise SystemExit("Local performance objectives failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    arguments = parser.parse_args()
    if not COMMIT.fullmatch(arguments.commit):
        parser.error("--commit requires the checked-out Git SHA-1")
    root = arguments.root.resolve()
    root.mkdir(exist_ok=False, parents=True)
    arguments.evidence.mkdir(exist_ok=True, parents=True)
    execute(root, arguments.evidence.resolve(), arguments.snapshot.resolve(), arguments.commit)


if __name__ == "__main__":
    main()
