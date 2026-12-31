"""Read-only research control-plane cycle.

This command composes existing audits. It never generates signals, records
future returns, seals a forward window, or submits broker orders.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import experiment_runner, roadmap as roadmap_module

ROOT = Path(__file__).resolve().parent.parent


def _run_module(module: str, at: str | None = None) -> dict[str, Any]:
    command = [sys.executable, "-m", module]
    if at and module in {"research.forward_preflight", "research.forward_cn83_preflight"}:
        command.extend(["--at", at])
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    output = completed.stdout.strip()
    try:
        report = json.loads(output)
    except (json.JSONDecodeError, TypeError):
        return {
            "status": "error",
            "returncode": completed.returncode,
            "error": "module did not return JSON",
            "stdout_tail": output[-500:],
            "stderr_tail": completed.stderr.strip()[-500:],
        }
    if completed.returncode:
        report = dict(report) if isinstance(report, dict) else {"report": report}
        report["status"] = "error"
        report["returncode"] = completed.returncode
    return report


def _dashboard_health(url: str) -> dict[str, Any]:
    endpoint = url.rstrip("/") + "/api/health"
    try:
        with urllib.request.urlopen(endpoint, timeout=3) as response:
            report = json.loads(response.read().decode("utf-8"))
        control_plane = report.get("control_plane")
        if not isinstance(control_plane, dict):
            return {
                "status": "stale",
                "http_status": 200,
                "endpoint": endpoint,
                "error": "Dashboard 未提供控制面新鲜度，不能确认其对应当前代码",
            }
        if control_plane.get("stale"):
            return {
                "status": "stale",
                "http_status": 200,
                "endpoint": endpoint,
                "control_plane": control_plane,
                "route_b_allowed": report.get("checks", {}).get("route_b_gate", {}).get("allowed"),
                "future_returns_recorded": report.get("future_returns_recorded"),
            }
        return {
            "status": report.get("status", "unknown"),
            "http_status": 200,
            "endpoint": endpoint,
            "control_plane": control_plane,
            "route_b_allowed": report.get("checks", {}).get("route_b_gate", {}).get("allowed"),
            "future_returns_recorded": report.get("future_returns_recorded"),
        }
    except (OSError, ValueError, urllib.error.URLError) as exc:
        return {"status": "unreachable", "endpoint": endpoint, "error": str(exc)}


def _roadmap_report() -> dict[str, Any]:
    try:
        roadmap = roadmap_module.load()
        return {
            "status": "ready",
            "as_of": roadmap["as_of"],
            "counts": roadmap["counts"],
        }
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return {"status": "error", "error": str(exc)}


def next_actions(
    health: dict[str, Any],
    cn14: dict[str, Any],
    cn83: dict[str, Any],
    dashboard: dict[str, Any] | None = None,
    runs: dict[str, Any] | None = None,
) -> list[str]:
    actions: list[str] = []
    if health.get("status") != "ready":
        actions.append("先修复 research.health，再运行任何研究流程。")
    if dashboard and dashboard.get("status") == "stale":
        actions.append("Dashboard 控制面已过期或未提供新鲜度，请重启 python3 -m research.studio 后再复核。")
    elif dashboard and dashboard.get("status") != "ready":
        actions.append("启动 python3 -m research.studio，再复核 Dashboard health。")
    if runs and any(row.get("status") == "invalid" for row in runs.get("runs", [])):
        actions.append("先修复无效的 experiment run manifest；无效产物不得进入 Dashboard 或晋级。")
    if not health.get("checks", {}).get("route_b_gate", {}).get("allowed", False):
        actions.append("Route B 继续保持 blocked；补齐身份、available_at、公司行为和权益证据。")
    if cn14.get("status") == "ready" and cn83.get("status") == "ready":
        actions.extend([
            "两个真实 preflight 都 ready：可以分别执行 python3 -m research.forward seal。",
            "seal 后等待未来收益到期，再更新前瞻评价；不要把 preflight 当收益样本。",
        ])
    else:
        actions.append("至少一个前瞻 preflight 尚未 ready；等待合法窗口，不执行 seal。")
    return actions


def run(at: str | None = None, dashboard_url: str = "http://127.0.0.1:8876") -> dict[str, Any]:
    health = _run_module("research.health")
    roadmap = _roadmap_report()
    cn14 = _run_module("research.forward_preflight", at=at)
    cn83 = _run_module("research.forward_cn83_preflight", at=at)
    dashboard = _dashboard_health(dashboard_url)
    runs = experiment_runner.summary()
    return {
        "version": "research-cycle-v1",
        "read_only": True,
        "signal_generated": False,
        "future_returns_recorded": False,
        "broker_order_submitted": False,
        "dry_run_at": at,
        "reports": {
            "health": health,
            "roadmap": roadmap,
            "cn14_preflight": cn14,
            "cn83_preflight": cn83,
            "dashboard": dashboard,
            "experiment_runs": runs,
        },
        "next_actions": next_actions(health, cn14, cn83, dashboard, runs),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--at", help="optional timezone-aware rehearsal time; never writes a seal")
    parser.add_argument("--dashboard-url", default="http://127.0.0.1:8876")
    args = parser.parse_args()
    report = run(at=args.at, dashboard_url=args.dashboard_url)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["reports"]["health"].get("status") == "error":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
