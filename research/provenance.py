"""Run provenance and artifact manifests for the local research studio."""
from __future__ import annotations

import platform
from importlib.metadata import version
from pathlib import Path

from . import lab
from .freeze import digest

SCHEMA_VERSION = 2


def snapshot_inputs(snapshot: dict[str, str], folder: Path, root: Path) -> dict[str, dict[str, object]]:
    """Return relative paths and actual/expected hashes for frozen inputs."""
    inputs = {}
    for name, expected in sorted(snapshot.items()):
        path = folder / name
        try:
            actual = digest(path)
        except OSError:
            actual = None
        inputs[name] = {
            "path": str(path.relative_to(root)),
            "sha256": actual,
            "expected_sha256": expected,
        }
    return inputs


def artifact_hashes(paths: dict[str, Path], root: Path) -> dict[str, dict[str, str]]:
    """Return stable relative paths and hashes for generated artifacts."""
    return {
        name: {"path": str(path.relative_to(root)), "sha256": digest(path)}
        for name, path in sorted(paths.items())
    }


def build_manifest(*, job: dict, status: str, started: str | None, finished: str | None,
                   inputs: dict[str, dict[str, object]], outputs: dict[str, dict[str, str]],
                   error: str | None = None) -> dict:
    """Build a JSON-safe manifest without credentials or machine-specific secrets."""
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run_id": job["id"],
        "status": status,
        "created": job["created"],
        "started": started,
        "finished": finished,
        "runtime": job['runtime'],
        "source": {
            "version": job["version"],
            "registry_hash": job["registry_hash"],
        },
        "protocol": {
            "parent": job["parent"],
            "branch_id": job["branch_id"],
            "experiment_id": job.get("experiment_id"),
            "registry_status": job["registry_status"],
        },
        "configuration": {
            "selected": job["selected"],
            "blend": job["blend"],
            "capital_profiles": job['capital_profiles'],
            "scenarios": job['scenarios'],
        },
        "data": {
            "development_end": job.get("development_end"),
            "snapshot": job["snapshot"],
            "inputs": inputs,
        },
        "outputs": outputs,
    }
    if error:
        manifest["error"] = error
    return manifest


def run_settings() -> dict:
    return dict(runtime=dict(python=platform.python_version(), platform=platform.platform(),
                             packages={name: version(name) for name in ('numpy', 'pandas', 'pyarrow')}),
                capital_profiles=list(lab.CAPITALS),
                scenarios={name: dict(fee_multiplier=fee, delay=delay)
                           for name, (fee, delay) in lab.SCENARIOS.items()})
