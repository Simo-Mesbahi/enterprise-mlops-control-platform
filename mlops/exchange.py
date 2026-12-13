"""Validate the SteelPricing model exchange envelope and a portable artifact."""

from __future__ import annotations

import argparse
from pathlib import Path

from .contracts import ModelExchange
from .registry import parse_artifact


def verify_exchange(manifest_file: Path, artifact_file: Path) -> ModelExchange:
    if manifest_file.stat().st_size > 32_768 or artifact_file.stat().st_size > 24_000:
        raise ValueError("Exchange package exceeds its byte limit")
    manifest = ModelExchange.model_validate_json(manifest_file.read_bytes())
    parse_artifact(artifact_file.read_bytes(), manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    manifest = verify_exchange(args.manifest, args.artifact)
    print(manifest.model_dump_json())


if __name__ == "__main__":
    main()
