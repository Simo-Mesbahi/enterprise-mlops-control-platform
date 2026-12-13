from __future__ import annotations

import argparse
import base64
import gzip
import json
from pathlib import Path

from mlops.common import sha256
from mlops.contracts import PortableForecast

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(
        description="Package a verified immutable Cloudflare Pages demo."
    )
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    evidence = args.evidence.resolve()
    release = json.loads((evidence / "release.json").read_bytes())
    raw_model = (evidence / "portable-forecast.json").read_bytes()
    model = PortableForecast.model_validate_json(raw_model)
    route = release["route"]
    if route["artifact_sha256"] != sha256(raw_model):
        raise SystemExit("Serving artifact does not match the evidence manifest")
    if len(release["models"]) < 2 or not release["deployment"]["rollback_verified"]:
        raise SystemExit("A verified initial/challenger release and rollback are required")
    media_types = {
        ".html": "text/html",
        ".js": "text/javascript",
        ".css": "text/css",
        ".json": "application/json",
        ".txt": "text/plain",
    }
    assets = {}
    dist = ROOT / "web" / "dist"
    serving = {
        "/" + path.relative_to(dist).as_posix(): path
        for path in dist.rglob("*")
        if path.is_file() and path.suffix in media_types
    }
    serving.update(
        {f"/evidence/{file}": evidence / file for file in ("release.json", "prometheus.txt")}
    )
    if "/index.html" not in serving:
        raise SystemExit("Build the React application before packaging")
    for route_path, file in serving.items():
        data = file.read_bytes()
        encoded = gzip.compress(data, compresslevel=9, mtime=0)
        assets[route_path] = (
            "gzip",
            media_types[file.suffix] + "; charset=utf-8",
            base64.b64encode(encoded).decode(),
        )
    worker = (ROOT / "web" / "worker.mjs").read_text()
    worker += (
        "\nexport default buildWorker("
        + ",".join(
            json.dumps(item, separators=(",", ":"), allow_nan=False)
            for item in (assets, route, model.model_dump(mode="json"))
        )
        + ");\n"
    )
    if len(worker.encode()) > 1_000_000:
        raise SystemExit("Worker bundle exceeds the demo transfer budget")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(worker)
    print(
        f"Packaged {len(assets)} public assets and model v{route['champion']}: {len(worker.encode())} bytes"
    )


if __name__ == "__main__":
    main()
