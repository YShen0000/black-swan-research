"""Read-only health summary for the research workbench.

This module only inspects existing frozen artifacts and audit reports.  It does
not generate signals, record future returns, submit orders, or change any gate.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import (catalog, free_source_audit, forward_cn83, forward_status, ftshare_etf_coverage,
               ftshare_etf_live_probe, organization, performance, route_b_gate, sources)
from .freeze import ROOT


HERE = Path(__file__).resolve().parent


def _check(name: str, function) -> tuple[dict, object | None]:
    try:
        value = function()
    except Exception as error:  # health must report a broken component, not hide it
        return {
            "name": name,
            "status": "error",
            "error": f"{type(error).__name__}: {error}",
        }, None
    return {"name": name, "status": "ok"}, value


def _factor_summary() -> dict:
    path = ROOT / "factor_input_audit" / "summary.json"
    if not path.is_file():
        return {"status": "missing", "path": str(path)}
    try:
        report = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return {"status": "invalid", "path": str(path), "error": f"{type(error).__name__}: {error}"}
    contract = report.get("evaluation_contract") or {}
    return {
        "status": "ready",
        "path": str(path),
        "snapshot": report.get("snapshot"),
        "factors": report.get("factors"),
        "input_ready": report.get("input_ready"),
        "return_backtest_admitted": report.get("return_backtest_admitted", False),
        "evaluation_contract": {
            "ready": bool(contract.get("ready", False)),
            "version": contract.get("version"),
            "capital_profiles": contract.get("capital_profiles", []),
            "cost_scenarios": contract.get("cost_scenarios", []),
            "windows": sorted((contract.get("windows") or {}).keys()),
            "crisis_windows": sorted((contract.get("crisis_windows") or {}).keys()),
        },
    }


def _route_b_scoped_summary() -> dict:
    path = ROOT / "route_b_data_gate" / "summary.json"
    if not path.is_file():
        return {"status": "missing", "path": str(path)}
    try:
        report = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return {"status": "invalid", "path": str(path), "error": f"{type(error).__name__}: {error}"}
    required = {"selected_symbols", "decisions", "overlap", "gap_counts", "decision"}
    missing = sorted(required - set(report))
    if missing:
        return {"status": "invalid", "path": str(path), "error": f"missing fields: {missing}"}
    return {
        "status": "ready",
        "path": str(path),
        "selected_symbols": report["selected_symbols"],
        "decisions": report["decisions"],
        "overlap": report["overlap"],
        "gap_counts": report["gap_counts"],
        "decision": report["decision"],
        "return_backtest_admitted": False,
    }


def _route_b_ftshare_contract_summary() -> dict:
    path = ROOT / "route_b_ftshare_contract" / "600518_202112.json"
    if not path.is_file():
        return {"status": "missing", "path": str(path)}
    try:
        report = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return {"status": "invalid", "path": str(path), "error": f"{type(error).__name__}: {error}"}
    required = {"market_announcements", "stock_announcements", "available_at_rows",
                "holder_entitlement_rows", "admission", "decision"}
    missing = sorted(required - set(report))
    if missing:
        return {"status": "invalid", "path": str(path), "error": f"missing fields: {missing}"}
    market = report["market_announcements"]
    stock = report["stock_announcements"]
    return {
        "status": "ok",
        "path": str(path),
        "market_window_respected": bool(market.get("window_respected")),
        "market_timestamp_precision": market.get("timestamp_precision"),
        "stock_window_respected": bool(stock.get("window_respected")),
        "stock_observed_range": [stock.get("observed_min"), stock.get("observed_max")],
        "available_at_rows": int(report["available_at_rows"]),
        "holder_entitlement_rows": int(report["holder_entitlement_rows"]),
        "contract_passed": bool(market.get("window_respected")) and bool(stock.get("window_respected")),
        "admission": bool(report["admission"]),
        "decision": report["decision"],
    }


def _route_b_holder_contract_summary() -> dict:
    path = ROOT / "route_b_holder_contract" / "600518_202112.json"
    if not path.is_file():
        return {"status": "missing", "path": str(path)}
    try:
        report = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return {"status": "invalid", "path": str(path), "error": f"{type(error).__name__}: {error}"}
    required = {"stock_share", "stock_share_chg", "holder_entitlement_fields", "admission", "decision"}
    missing = sorted(required - set(report))
    if missing:
        return {"status": "invalid", "path": str(path), "error": f"missing fields: {missing}"}
    changes = report["stock_share_chg"]
    shares = report["stock_share"]
    entitlement_fields = list(report["holder_entitlement_fields"])
    return {
        "status": "ok",
        "path": str(path),
        "holder_rows": int(changes.get("total_items") or changes.get("rows_returned") or 0),
        "holder_columns": changes.get("columns", []),
        "company_snapshot_rows": int(shares.get("total_items") or shares.get("rows_returned") or 0),
        "company_snapshot_columns": shares.get("columns", []),
        "holder_entitlement_fields": entitlement_fields,
        "holder_entitlement_proven": bool(entitlement_fields),
        "admission": bool(report["admission"]),
        "decision": report["decision"],
    }


def _route_b_ftshare_coverage_summary() -> dict:
    path = ROOT / "route_b_ftshare_coverage" / "summary.json"
    if not path.is_file():
        return {"status": "missing", "path": str(path)}
    try:
        report = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return {"status": "invalid", "path": str(path), "error": f"{type(error).__name__}: {error}"}
    required = {"version", "sample_pairs", "available_at_rows", "fundamental_events_global",
                "fundamental_codes_with_rows", "mapping_allowed", "route_b_admission", "decision"}
    missing = sorted(required - set(report))
    if missing:
        return {"status": "invalid", "path": str(path), "error": f"missing fields: {missing}"}
    global_fundamental = report["fundamental_events_global"]
    return {
        "status": "ready",
        "path": str(path),
        "version": report["version"],
        "sample_pairs": int(report["sample_pairs"]),
        "available_at_rows": int(report["available_at_rows"]),
        "fundamental_events_rows": int(global_fundamental.get("rows", 0)),
        "fundamental_available_at_rows": int(global_fundamental.get("available_at_rows", 0)),
        "fundamental_codes_with_rows": int(report["fundamental_codes_with_rows"]),
        "mapping_allowed": bool(report["mapping_allowed"]),
        "route_b_admission": bool(report["route_b_admission"]),
        "decision": report["decision"],
    }


def _route_a_etf_coverage_summary() -> dict:
    try:
        catalog_report = ftshare_etf_coverage.audit()
    except (FileNotFoundError, OSError, ValueError) as error:
        catalog_report = {
            "status": "missing",
            "missing_at_asof": [],
            "note": f"FTShare catalog coverage unavailable: {type(error).__name__}: {error}",
        }
    live_path = ftshare_etf_live_probe.OUTPUT
    try:
        live_report = json.loads(live_path.read_text(encoding="utf8"))
        required = {"status", "symbols", "missing", "read_only", "historical_research_admission"}
        missing = sorted(required - set(live_report))
        if missing:
            raise ValueError(f"missing fields: {missing}")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        live_report = {
            "status": "missing",
            "symbols": [],
            "missing": [],
            "read_only": True,
            "historical_research_admission": False,
            "decision": f"FTShare live ETF probe unavailable: {type(error).__name__}: {error}",
        }
    return {
        "status": "ok",
        "read_only": bool(live_report["read_only"]),
        "coverage_status": live_report["status"],
        "catalog_status": catalog_report["status"],
        "asof": live_report.get("requested_end") or catalog_report.get("asof"),
        "latest_observed_trade_date": catalog_report.get("latest_observed_trade_date"),
        "symbols": live_report.get("symbols", []),
        "missing_at_asof": catalog_report.get("missing_at_asof", []),
        "endpoint_missing": live_report.get("missing", []),
        "historical_research_admission": bool(live_report["historical_research_admission"]),
        "decision": (
            f"catalog={catalog_report['status']}; endpoint={live_report['status']}; "
            "live coverage does not replace a frozen historical snapshot"
        ),
    }


def audit() -> dict:
    """Return a compact, machine-readable view of the current workbench state."""
    jobs = {
        "organization": organization.audit,
        "catalog": catalog.inspect,
        "sources": sources.inspect,
        "route_a_forward": forward_status.status_payload,
        "route_a_candidate_forward": forward_cn83.status,
        "route_a_etf_coverage": _route_a_etf_coverage_summary,
        "route_b_scoped_audit": _route_b_scoped_summary,
        "route_b_ftshare_contract": _route_b_ftshare_contract_summary,
        "route_b_holder_contract": _route_b_holder_contract_summary,
        "route_b_ftshare_coverage": _route_b_ftshare_coverage_summary,
        "route_b_gate": route_b_gate.evaluate,
        "performance_cache": performance.cache_status,
        "free_sources": free_source_audit.audit,
    }
    with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as executor:
        pending = {
            name: executor.submit(_check, name, function)
            for name, function in jobs.items()
        }
        reports = {name: future.result() for name, future in pending.items()}
    organization_check, organization_report = reports["organization"]
    catalog_check, catalog_report = reports["catalog"]
    sources_check, sources_report = reports["sources"]
    forward_check, forward_report = reports["route_a_forward"]
    candidate_forward_check, candidate_forward_report = reports["route_a_candidate_forward"]
    etf_coverage_check, etf_coverage_report = reports["route_a_etf_coverage"]
    scoped_route_b_check, scoped_route_b_report = reports["route_b_scoped_audit"]
    ftshare_contract_check, ftshare_contract_report = reports["route_b_ftshare_contract"]
    holder_contract_check, holder_contract_report = reports["route_b_holder_contract"]
    ftshare_coverage_check, ftshare_coverage_report = reports["route_b_ftshare_coverage"]
    gate_check, gate_report = reports["route_b_gate"]
    performance_check, performance_report = reports["performance_cache"]
    free_check, free_report = reports["free_sources"]

    operational = [organization_check, catalog_check, sources_check, performance_check, forward_check,
                   candidate_forward_check, scoped_route_b_check, ftshare_contract_check,
                   holder_contract_check, ftshare_coverage_check, gate_check, free_check, etf_coverage_check]
    status = "ready" if all(item["status"] == "ok" for item in operational) else "degraded"

    checks = {
        "organization": {
            **organization_check,
            "counts": (organization_report or {}).get("counts", {}),
            "audit_status": (organization_report or {}).get("status"),
        },
        "catalog": {
            **catalog_check,
            "snapshot": (catalog_report or {}).get("snapshot"),
            "audit_status": (catalog_report or {}).get("status"),
            "freshness": (catalog_report or {}).get("freshness", {}),
        },
        "sources": {
            **sources_check,
            "audit_status": (sources_report or {}).get("status"),
            "missing": (sources_report or {}).get("missing", []),
            "invalid": (sources_report or {}).get("invalid", []),
        },
        "performance_cache": {
            **performance_check,
            "ready": (performance_report or {}).get("ready", False),
            "files": len((performance_report or {}).get("files", [])),
        },
        "route_a_forward": {
            **forward_check,
            "complete": (forward_report or {}).get("complete", False),
            "recorded_count": (forward_report or {}).get("recorded_count", 0),
            "total": len((forward_report or {}).get("months", [])),
            "estimated_window": (forward_report or {}).get("estimated_window"),
            "future_returns_recorded": (forward_report or {}).get("future_returns_recorded", False),
        },
        "route_a_candidate_forward": {
            **candidate_forward_check,
            "protocol": (candidate_forward_report or {}).get("protocol", "CN83-FWD1"),
            "target_key": (candidate_forward_report or {}).get("target_key"),
            "recorded_count": (candidate_forward_report or {}).get("recorded_count", 0),
            "total": len((candidate_forward_report or {}).get("months", [])),
            "next_action": (candidate_forward_report or {}).get("next_action"),
            "future_returns_recorded": (candidate_forward_report or {}).get("future_returns_recorded", False),
        },
        "route_a_etf_coverage": {
            **etf_coverage_check,
            "coverage_status": (etf_coverage_report or {}).get("coverage_status", "missing"),
            "catalog_status": (etf_coverage_report or {}).get("catalog_status", "missing"),
            "asof": (etf_coverage_report or {}).get("asof"),
            "latest_observed_trade_date": (etf_coverage_report or {}).get("latest_observed_trade_date"),
            "symbols": (etf_coverage_report or {}).get("symbols", []),
            "missing_at_asof": (etf_coverage_report or {}).get("missing_at_asof", []),
            "endpoint_missing": (etf_coverage_report or {}).get("endpoint_missing", []),
            "historical_research_admission": (etf_coverage_report or {}).get("historical_research_admission", False),
            "read_only": (etf_coverage_report or {}).get("read_only", True),
            "decision": (etf_coverage_report or {}).get("decision"),
        },
        "route_b_gate": {
            **gate_check,
            "allowed": (gate_report or {}).get("allowed", False),
            "decision": (gate_report or {}).get("decision"),
            "reason_count": len((gate_report or {}).get("reasons", [])),
        },
        "route_b_scoped_audit": {
            **scoped_route_b_check,
            "selected_symbols": (scoped_route_b_report or {}).get("selected_symbols", 0),
            "decisions": (scoped_route_b_report or {}).get("decisions", {}),
            "overlap": (scoped_route_b_report or {}).get("overlap", {}),
            "gap_counts": (scoped_route_b_report or {}).get("gap_counts", {}),
            "decision": (scoped_route_b_report or {}).get("decision"),
            "return_backtest_admitted": (scoped_route_b_report or {}).get("return_backtest_admitted", False),
        },
        "route_b_ftshare_contract": {
            **ftshare_contract_check,
            "market_window_respected": (ftshare_contract_report or {}).get("market_window_respected"),
            "market_timestamp_precision": (ftshare_contract_report or {}).get("market_timestamp_precision"),
            "stock_window_respected": (ftshare_contract_report or {}).get("stock_window_respected"),
            "stock_observed_range": (ftshare_contract_report or {}).get("stock_observed_range"),
            "available_at_rows": (ftshare_contract_report or {}).get("available_at_rows", 0),
            "holder_entitlement_rows": (ftshare_contract_report or {}).get("holder_entitlement_rows", 0),
            "contract_passed": (ftshare_contract_report or {}).get("contract_passed", False),
            "admission": (ftshare_contract_report or {}).get("admission", False),
            "decision": (ftshare_contract_report or {}).get("decision"),
        },
        "route_b_holder_contract": {
            **holder_contract_check,
            "holder_rows": (holder_contract_report or {}).get("holder_rows", 0),
            "holder_columns": (holder_contract_report or {}).get("holder_columns", []),
            "company_snapshot_rows": (holder_contract_report or {}).get("company_snapshot_rows", 0),
            "company_snapshot_columns": (holder_contract_report or {}).get("company_snapshot_columns", []),
            "holder_entitlement_fields": (holder_contract_report or {}).get("holder_entitlement_fields", []),
            "holder_entitlement_proven": (holder_contract_report or {}).get("holder_entitlement_proven", False),
            "admission": (holder_contract_report or {}).get("admission", False),
            "decision": (holder_contract_report or {}).get("decision"),
        },
        "route_b_ftshare_coverage": {
            **ftshare_coverage_check,
            "version": (ftshare_coverage_report or {}).get("version"),
            "sample_pairs": (ftshare_coverage_report or {}).get("sample_pairs", 0),
            "available_at_rows": (ftshare_coverage_report or {}).get("available_at_rows", 0),
            "fundamental_events_rows": (ftshare_coverage_report or {}).get("fundamental_events_rows", 0),
            "fundamental_available_at_rows": (ftshare_coverage_report or {}).get("fundamental_available_at_rows", 0),
            "fundamental_codes_with_rows": (ftshare_coverage_report or {}).get("fundamental_codes_with_rows", 0),
            "mapping_allowed": (ftshare_coverage_report or {}).get("mapping_allowed", False),
            "route_b_admission": (ftshare_coverage_report or {}).get("route_b_admission", False),
            "decision": (ftshare_coverage_report or {}).get("decision"),
        },
        "free_sources": {
            **free_check,
            "audit_status": (free_report or {}).get("status"),
            "available_count": (free_report or {}).get("available_count", 0),
            "file_count": len((free_report or {}).get("files", [])),
            "route_b_admission": (free_report or {}).get("route_b_admission", False),
            "quark_semantic_status": ((free_report or {}).get("quark_semantic") or {}).get("status"),
            "quark_semantic_ready": ((free_report or {}).get("quark_semantic") or {}).get("semantic_ready", False),
        },
        "factor_input_audit": _factor_summary(),
    }

    next_actions = []
    if not checks["performance_cache"].get("ready"):
        next_actions.append("重建性能缓存：python3 -m research.performance")
    if checks["route_a_forward"].get("recorded_count", 0) < checks["route_a_forward"].get("total", 0):
        next_actions.append("在合法封存窗口后运行：python3 -m research.forward_preflight")
    if checks["route_a_candidate_forward"].get("recorded_count", 0) < checks["route_a_candidate_forward"].get("total", 0):
        next_actions.append("先运行：python3 -m research.forward_cn83_preflight；仅 ready 后封存 CN83")
    if checks["route_a_etf_coverage"].get("coverage_status") != "healthy":
        missing = checks["route_a_etf_coverage"].get("endpoint_missing", [])
        suffix = f"（缺失：{', '.join(missing)}）" if missing else ""
        next_actions.append(f"补齐 Route A ETF 的 FTShare 实时接口覆盖{suffix}；不要静默替换数据源")
    if checks["route_a_etf_coverage"].get("catalog_status") != "healthy":
        next_actions.append("catalog 仍有 ETF 历史覆盖缺口；live probe 不能替代冻结历史快照")
    if not checks["route_b_gate"].get("allowed"):
        next_actions.append("继续补齐 Route B 身份、available_at、公司行为和持有人权益证据；不要运行股票收益回测")

    return {
        "version": "research-health-v1",
        "status": status,
        "read_only": True,
        "signal_generated": False,
        "future_returns_recorded": False,
        "broker_order_submitted": False,
        "checks": checks,
        "next_actions": next_actions,
        "note": "只聚合已有审计产物；Route B 的 blocked 是准入结论，不等于因子已经失败。",
    }


def main() -> None:
    print(json.dumps(audit(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
