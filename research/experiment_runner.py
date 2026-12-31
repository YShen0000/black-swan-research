"""Run only pre-registered experiments and preserve immutable evidence.

The runner is intentionally narrow.  An experiment must declare a ``runner``
object in ``research/experiments.json`` before it can execute.  The declaration
pins the module, arguments, frozen inputs, required gates, and output paths.
There is no shell, no ad-hoc argument override, and no automatic promotion.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import gates, provenance

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DEFAULT_REGISTRY = HERE / "experiments.json"
DEFAULT_RUNS = HERE / "runs"
MANIFEST_NAME = "run_manifest.json"
MANIFEST_VERSION = 1
RUNNABLE_STATUSES = {"exploration", "audited", "candidate", "forward_locked", "paper"}
REQUIRED_RUN_FIELDS = {"module", "args", "outputs", "data_files", "required_gates"}
CONTROL_ONLY_PATHS = {
    "research/branches.json", "research/experiments.json", "research/routes.json",
    "research/roadmap.json", "research/roadmap_index.json", "research/program.json",
    "research/WORKBENCH.md", "research/PROGRAM.md", "research/RECURSIVE_PLAN.md",
    "research/ROADMAP.md", "research/ARCHITECTURE.md",
    "research/REVIEW_2026-12-31.md",
}
RUNNER_IRRELEVANT_PATHS = {
    "research/studio.py", "research/studio.html", "research/studio_test.py",
}


class RunnerError(RuntimeError):
    """Raised when a declared experiment cannot be run or verified."""


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _json_digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf8")
    return hashlib.sha256(payload).hexdigest()


def _relative_file(root: Path, value: str, field: str, *, must_exist: bool = True) -> Path:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise RunnerError(f"{field} must be a non-empty relative path")
    relative = Path(value)
    if ".." in relative.parts:
        raise RunnerError(f"{field} may not escape the repository: {value}")
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise RunnerError(f"{field} escapes the repository: {value}")
    if must_exist and not path.is_file():
        raise RunnerError(f"{field} does not exist: {value}")
    return path


def _git_state(root: Path) -> tuple[str, bool]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True,
        capture_output=True, text=True,
    ).stdout.strip()
    dirty = bool(subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"], cwd=root,
        check=True, capture_output=True, text=True,
    ).stdout.strip())
    if not commit:
        raise RunnerError("git HEAD is empty")
    return commit, dirty


def _source_matches(root: Path, current_commit: str, pinned_commit: str) -> bool:
    """Allow metadata-only descendants while keeping code pinned."""
    if current_commit.startswith(pinned_commit):
        return True
    if not pinned_commit or not all(character in "0123456789abcdef" for character in pinned_commit):
        return False
    changed = subprocess.run(
        ["git", "diff", "--name-only", f"{pinned_commit}..{current_commit}"], cwd=root,
        check=True, capture_output=True, text=True,
    ).stdout.splitlines()
    return bool(changed) and all(
        path in CONTROL_ONLY_PATHS
        or path in RUNNER_IRRELEVANT_PATHS
        or path.startswith("research/runs/")
        or (path.startswith("research/CN") and path.endswith(".md"))
        for path in changed
    )


def _load_record(experiment_id: str, registry_path: Path) -> tuple[dict, dict]:
    try:
        registry = json.loads(registry_path.read_text(encoding="utf8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RunnerError(f"cannot read registry: {error}") from error
    records = registry.get("experiments")
    if not isinstance(records, list):
        raise RunnerError("registry.experiments must be a list")
    matches = [row for row in records if isinstance(row, dict) and row.get("id") == experiment_id]
    if len(matches) != 1:
        raise RunnerError(f"experiment is not uniquely registered: {experiment_id}")
    return matches[0], {row.get("id"): row for row in records if isinstance(row, dict)}


def _validate_record(record: dict, records: dict, root: Path, current_commit: str,
                     dirty: bool, today: str) -> dict:
    experiment_id = record.get("id", "<missing>")
    if record.get("status") not in RUNNABLE_STATUSES:
        raise RunnerError(f"{experiment_id} has non-runnable status: {record.get('status')!r}")
    source_commit = record.get("source_commit")
    if (not isinstance(source_commit, str) or source_commit == "working-tree"
            or not _source_matches(root, current_commit, source_commit)):
        raise RunnerError(f"{experiment_id} source_commit is not the current HEAD")
    if dirty:
        raise RunnerError("working tree is dirty; commit source changes before running")
    development_end = record.get("development_end")
    if not isinstance(development_end, str) or development_end > today:
        raise RunnerError(f"{experiment_id} has a future or invalid development_end")
    dependencies = record.get("depends_on", [])
    if not isinstance(dependencies, list):
        raise RunnerError(f"{experiment_id}.depends_on must be a list")
    for dependency in dependencies:
        parent = records.get(dependency)
        if not isinstance(parent, dict):
            raise RunnerError(f"{experiment_id} depends on missing experiment {dependency}")
        if parent.get("status") in {"blocked", "rejected", "retired"}:
            raise RunnerError(f"{experiment_id} depends on unavailable experiment {dependency}")
        result_file = parent.get("result_file")
        if result_file:
            _relative_file(root, result_file, f"dependency {dependency}.result_file")

    declaration = record.get("runner")
    if not isinstance(declaration, dict):
        raise RunnerError(f"{experiment_id} has no runner declaration")
    missing = REQUIRED_RUN_FIELDS - declaration.keys()
    if missing:
        raise RunnerError(f"{experiment_id}.runner missing fields: {sorted(missing)}")
    module = declaration.get("module")
    args = declaration.get("args")
    outputs = declaration.get("outputs")
    data_files = declaration.get("data_files")
    required_gates = declaration.get("required_gates")
    if (not isinstance(module, str) or not module or not isinstance(args, list)
            or not all(isinstance(value, str) for value in args)):
        raise RunnerError(f"{experiment_id}.runner module/args are invalid")
    if (not isinstance(outputs, list) or not outputs or
            not all(isinstance(value, str) for value in outputs)):
        raise RunnerError(f"{experiment_id}.runner.outputs must be a non-empty list")
    if (not isinstance(data_files, list) or not data_files or
            not all(isinstance(value, str) for value in data_files)):
        raise RunnerError(f"{experiment_id}.runner.data_files must be a non-empty list")
    if (not isinstance(required_gates, list) or not required_gates or
            not set(required_gates).issubset(set(gates.COMMON_GATES))):
        raise RunnerError(f"{experiment_id}.runner.required_gates are invalid")
    acceptance = record.get("acceptance_gate", {})
    if not isinstance(acceptance, dict) or not all(acceptance.get(name) is True for name in required_gates):
        raise RunnerError(f"{experiment_id} has not passed its required gates")
    timeout = declaration.get("timeout_seconds", 1800)
    if not isinstance(timeout, int) or timeout <= 0 or timeout > 24 * 60 * 60:
        raise RunnerError(f"{experiment_id}.runner.timeout_seconds is invalid")

    for path in data_files:
        _relative_file(root, path, f"{experiment_id}.runner.data_files")
    for output in outputs:
        if "{run_dir}" not in output:
            raise RunnerError(f"output must be isolated under {{run_dir}}: {output}")
    if "{run_dir}" not in " ".join(args):
        raise RunnerError(f"{experiment_id}.runner.args must reference {{run_dir}}")
    if any("future_return" in value.lower() for value in args + outputs + data_files):
        raise RunnerError(f"{experiment_id}.runner declares a future-return field")
    return declaration


def _data_records(root: Path, paths: list[str]) -> list[dict[str, Any]]:
    return [{"path": path, "sha256": digest(_relative_file(root, path, "data file"))} for path in paths]


def _render(value: str, run_dir: Path) -> str:
    return value.replace("{run_dir}", str(run_dir))


def _run_fingerprint(experiment_id: str, declaration: dict, data: list[dict],
                     source_pin: str) -> str:
    return _json_digest({
        "experiment_id": experiment_id,
        "source_pin": source_pin,
        "declaration": declaration,
        "data": data,
    })


def _manifest_payload(manifest: dict) -> dict:
    payload = dict(manifest)
    payload.pop("manifest_sha256", None)
    return payload


def _write_manifest(path: Path, manifest: dict) -> None:
    payload = _manifest_payload(manifest)
    payload["manifest_sha256"] = _json_digest(payload)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf8")


def verify_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(path.read_text(encoding="utf8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RunnerError(f"cannot read run manifest: {error}") from error
    required = {"manifest_version", "schema_version", "run_id", "experiment_id", "status",
                "source_commit", "command", "data", "outputs", "input_hashes", "artifacts",
                "future_returns_recorded", "promoted", "manifest_sha256", "repository_root", "logs"}
    missing = required - manifest.keys()
    if missing:
        raise RunnerError(f"run manifest missing fields: {sorted(missing)}")
    if manifest["manifest_version"] != MANIFEST_VERSION:
        raise RunnerError("unsupported run manifest version")
    if manifest["schema_version"] != provenance.SCHEMA_VERSION:
        raise RunnerError("unsupported provenance schema version")
    if manifest["future_returns_recorded"] is not False:
        raise RunnerError("run manifest records future returns")
    if manifest["promoted"] is not False:
        raise RunnerError("runner cannot promote an experiment")
    if manifest["manifest_sha256"] != _json_digest(_manifest_payload(manifest)):
        raise RunnerError("run manifest hash mismatch")
    repository_root = Path(manifest["repository_root"]).resolve()
    if not repository_root.is_dir():
        raise RunnerError("run manifest repository_root does not exist")
    input_rows = manifest["data"].get("inputs") if isinstance(manifest["data"], dict) else None
    if not isinstance(input_rows, dict):
        raise RunnerError("run manifest data.inputs must be an object")
    if not isinstance(manifest["outputs"], dict):
        raise RunnerError("run manifest outputs must be an object")
    groups = (("data", list(input_rows.values())), ("artifacts", manifest["artifacts"]),
              ("logs", manifest["logs"]))
    for group, rows in groups:
        if not isinstance(rows, list):
            raise RunnerError(f"run manifest {group} must be a list")
        for row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get("path"), str)
                    or not isinstance(row.get("sha256"), str)
                    or len(row["sha256"]) != 64):
                raise RunnerError(f"run manifest {group} has an invalid hash record")
            artifact = (repository_root / row["path"]).resolve()
            if not artifact.is_relative_to(repository_root):
                raise RunnerError(f"run artifact escapes repository: {row['path']}")
            if not artifact.is_file() or digest(artifact) != row["sha256"]:
                raise RunnerError(f"run artifact hash mismatch: {row['path']}")
    return manifest


def run_experiment(experiment_id: str, *, registry_path: Path = DEFAULT_REGISTRY,
                   root: Path = REPO, runs_dir: Path = DEFAULT_RUNS,
                   now: datetime | None = None) -> dict:
    """Run one declared experiment, or return its verified immutable receipt."""
    root = root.resolve()
    runs_dir = runs_dir.resolve()
    current_commit, dirty = _git_state(root)
    record, records = _load_record(experiment_id, registry_path)
    declaration = _validate_record(record, records, root, current_commit, dirty,
                                   (now or datetime.now(timezone.utc)).date().isoformat())
    data = _data_records(root, declaration["data_files"])
    fingerprint = _run_fingerprint(experiment_id, declaration, data, record["source_commit"])
    run_id = f"{experiment_id}-{fingerprint[:16]}"
    run_dir = runs_dir / experiment_id / run_id
    manifest_path = run_dir / MANIFEST_NAME
    if manifest_path.exists():
        manifest = verify_manifest(manifest_path)
        if manifest["run_id"] != run_id or manifest["experiment_id"] != experiment_id:
            raise RunnerError("existing run manifest identity mismatch")
        return {**manifest, "reused": True, "manifest_path": str(manifest_path)}

    if run_dir.exists():
        raise RunnerError(f"run directory exists without a valid manifest: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=False)
    command = [sys.executable, "-m", declaration["module"],
               *[_render(value, run_dir) for value in declaration["args"]]]
    started = datetime.now(timezone.utc)
    stdout_path = run_dir / "stdout.log"
    stderr_path = run_dir / "stderr.log"
    try:
        result = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                timeout=declaration.get("timeout_seconds", 1800), check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        stdout = getattr(error, "stdout", "") or ""
        stderr = getattr(error, "stderr", "") or str(error)
        result = type("Completed", (), {"returncode": 124, "stdout": stdout, "stderr": stderr})()
    stdout_path.write_text(result.stdout, encoding="utf8")
    stderr_path.write_text(result.stderr, encoding="utf8")
    artifacts = []
    error = None
    for template in declaration["outputs"]:
        output = Path(_render(template, run_dir))
        if not output.is_absolute():
            output = (root / output).resolve()
        if not output.is_file() or not output.resolve().is_relative_to(run_dir):
            error = f"declared output missing or outside run directory: {template}"
            status = "failed"
        else:
            artifacts.append({"path": str(output.resolve().relative_to(root)),
                              "sha256": digest(output), "bytes": output.stat().st_size})
            status = "completed" if result.returncode == 0 else "failed"
            error = None
        if status == "failed":
            break
    if result.returncode != 0 and error is None:
        error = f"experiment command exited with {result.returncode}"
    finished = datetime.now(timezone.utc)
    output_records = {f"artifact_{index}": {"path": item["path"], "sha256": item["sha256"]}
                      for index, item in enumerate(artifacts)}
    log_records = {f"log_{index}": {"path": item["path"], "sha256": item["sha256"]}
                   for index, item in enumerate([
                       {"path": str(stdout_path.resolve().relative_to(root)), "sha256": digest(stdout_path)},
                       {"path": str(stderr_path.resolve().relative_to(root)), "sha256": digest(stderr_path)},
                   ])}
    output_records.update(log_records)
    settings = provenance.run_settings()
    job = {
        "id": run_id,
        "created": started.isoformat(),
        "runtime": settings["runtime"],
        "version": current_commit,
        "registry_hash": digest(registry_path),
        "parent": record.get("depends_on", []),
        "branch_id": record["branch"],
        "experiment_id": experiment_id,
        "registry_status": record["status"],
        "selected": [declaration["module"]],
        "blend": {},
        "capital_profiles": record["capital_profiles"],
        "scenarios": record["cost_scenarios"],
        "snapshot": record["data_snapshot"],
        "development_end": record["development_end"],
    }
    input_records = {item["path"]: {"path": item["path"], "sha256": item["sha256"],
                                     "expected_sha256": item["sha256"]} for item in data}
    manifest = provenance.build_manifest(
        job=job, status=status, started=started.isoformat(), finished=finished.isoformat(),
        inputs=input_records, outputs=output_records, error=error,
    )
    manifest.update({
        "manifest_version": MANIFEST_VERSION,
        "run_id": run_id,
        "experiment_id": experiment_id,
        "source_commit": current_commit,
        "repository_root": str(root),
        "command": command,
        "returncode": result.returncode,
        "input_hashes": data,
        "artifacts": artifacts,
        "logs": [
            {"path": str(stdout_path.resolve().relative_to(root)), "sha256": digest(stdout_path)},
            {"path": str(stderr_path.resolve().relative_to(root)), "sha256": digest(stderr_path)},
        ],
        "future_returns_recorded": False,
        "promoted": False,
    })
    if error:
        manifest["error"] = error
    _write_manifest(manifest_path, manifest)
    if status != "completed":
        raise RunnerError(error or "experiment failed")
    return {**manifest, "reused": False, "manifest_path": str(manifest_path)}


def summary(runs_dir: Path = DEFAULT_RUNS) -> dict[str, Any]:
    """Read run receipts without executing or mutating anything."""
    rows = []
    if runs_dir.exists():
        for path in sorted(runs_dir.glob("*/**/" + MANIFEST_NAME)):
            try:
                manifest = verify_manifest(path)
                rows.append({"run_id": manifest["run_id"], "experiment_id": manifest["experiment_id"],
                             "status": manifest["status"], "manifest_path": str(path),
                             "source_commit": manifest["source_commit"]})
            except RunnerError as error:
                rows.append({"manifest_path": str(path), "status": "invalid", "error": str(error)})
    return {"version": "experiment-runner-v1", "read_only": True, "runs": rows,
            "valid": sum(row["status"] != "invalid" for row in rows)}


def plan(*, registry_path: Path = DEFAULT_REGISTRY, root: Path = REPO,
         runs_dir: Path = DEFAULT_RUNS, now: datetime | None = None) -> dict[str, Any]:
    """Audit every registered experiment without executing or mutating anything."""
    root = root.resolve()
    runs_dir = runs_dir.resolve()
    try:
        registry = json.loads(registry_path.read_text(encoding="utf8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RunnerError(f"cannot read registry: {error}") from error
    records = registry.get("experiments")
    if not isinstance(records, list):
        raise RunnerError("registry.experiments must be a list")
    record_map = {row.get("id"): row for row in records if isinstance(row, dict)}
    current_commit, dirty = _git_state(root)
    today = (now or datetime.now(timezone.utc)).date().isoformat()
    rows = []
    for record in sorted((row for row in records if isinstance(row, dict)),
                         key=lambda row: str(row.get("id", ""))):
        experiment_id = record.get("id", "<missing>")
        row = {"experiment_id": experiment_id, "registry_status": record.get("status"),
               "runnable": False, "existing_receipt": False}
        try:
            declaration = _validate_record(record, record_map, root, current_commit, dirty, today)
            data = _data_records(root, declaration["data_files"])
            fingerprint = _run_fingerprint(experiment_id, declaration, data, record["source_commit"])
            run_id = f"{experiment_id}-{fingerprint[:16]}"
            manifest_path = runs_dir / experiment_id / run_id / MANIFEST_NAME
            row.update({"runnable": True, "run_id": run_id,
                        "manifest_path": str(manifest_path), "existing_receipt": False})
            if manifest_path.is_file():
                try:
                    verify_manifest(manifest_path)
                except RunnerError as error:
                    row.update({"runnable": False, "action": "invalid_receipt",
                                "reason": str(error)})
                else:
                    row.update({"existing_receipt": True, "action": "reuse"})
            elif manifest_path.parent.exists():
                row.update({"runnable": False, "action": "incomplete_run",
                            "reason": "run directory exists without a manifest"})
            else:
                row["action"] = "run"
        except RunnerError as error:
            row["reason"] = str(error)
        rows.append(row)
    return {"version": "experiment-runner-plan-v1", "read_only": True,
            "source_commit": current_commit, "working_tree_dirty": dirty,
            "experiments": rows,
            "ready": sum(row["runnable"] for row in rows),
            "blocked": sum(not row["runnable"] for row in rows)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="action", required=True)
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("experiment_id")
    run_parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    run_parser.add_argument("--root", type=Path, default=REPO)
    run_parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("manifest", type=Path)
    summary_parser = subparsers.add_parser("summary")
    summary_parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    plan_parser = subparsers.add_parser("plan")
    plan_parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    plan_parser.add_argument("--root", type=Path, default=REPO)
    plan_parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    args = parser.parse_args()
    if args.action == "run":
        print(json.dumps(run_experiment(args.experiment_id, registry_path=args.registry,
                                        root=args.root, runs_dir=args.runs), ensure_ascii=False, indent=2))
    elif args.action == "verify":
        print(json.dumps(verify_manifest(args.manifest), ensure_ascii=False, indent=2))
    else:
        if args.action == "summary":
            result = summary(args.runs)
        else:
            result = plan(registry_path=args.registry, root=args.root, runs_dir=args.runs)
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
