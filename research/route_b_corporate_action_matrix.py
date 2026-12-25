"""Classify Route-B corporate-action exceptions without admitting them to returns."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE / "output"
DEFAULT_OUTPUT = DEFAULT_ROOT / "route_b_corporate_action_matrix"
DEFAULT_SHARE_CHANGE = HERE.parents[1] / "strat-factorResearch" / "external" / "free" / "share_change.parquet"
DEFAULT_RIGHTS_ISSUE = HERE.parents[1] / "strat-factorResearch" / "external" / "free" / "rights_issue.parquet"


def _sha256(path: Path) -> str:
    return hashlib.file_digest(path.open("rb"), "sha256").hexdigest()


def _same(left: object, right: object) -> bool:
    if pd.isna(left) or pd.isna(right):
        return False
    return abs(float(left) - float(right)) <= 1e-9


def _classify(row: pd.Series) -> tuple[str, str]:
    missing = int(row.missing_days)
    halts = int(row.full_day_halts)
    distribution = int(row.distribution_rows) > 0
    factor = _same(row.factor, row.adj_factor)
    share_change = int(row.share_change_rows) > 0
    rights_issue = int(row.rights_issue_rows) > 0
    share_change_reason = str(row.share_change_reason)
    if share_change and factor and "转增" in share_change_reason:
        if missing and halts == missing:
            return "halt_plus_share_change_and_factor", "share-change and factor rows align with the event day; holder and timing semantics remain unverified"
        return "share_change_and_factor", "independent share-change row aligns with the event day; holder entitlement and implementation timing remain unverified"
    if rights_issue and factor:
        if missing and halts == missing:
            return "halt_plus_rights_issue_and_factor", "rights-issue schedule overlaps the event window and factor rows align; holder entitlement and implementation timing remain unverified"
        return "rights_issue_and_factor", "independent rights-issue schedule overlaps the event window and factor rows align; holder entitlement and implementation timing remain unverified"
    if missing and halts == missing and distribution:
        return "halt_plus_distribution_and_factor", "halt and distribution/factor evidence exist; holder and timing semantics remain unverified"
    if missing and halts == missing:
        return "halt_and_factor", "all missing calendar days have a full-day halt record; resume and adjustment semantics remain unverified"
    if distribution and factor:
        return "distribution_and_factor", "distribution and adjustment-factor rows exist; entitlement and implementation timing remain unverified"
    if factor:
        return "factor_only", "adjustment factor matches, but no independent halt or distribution path explains the gap"
    return "unresolved", "no sufficient external evidence path explains the large gap"


def build_large(large: pd.DataFrame, share_change: pd.DataFrame | None = None,
                rights_issue: pd.DataFrame | None = None) -> pd.DataFrame:
    required = {
        "symbol", "day", "st", "split", "adj_factor", "missing_days", "full_day_halts",
        "factor_rows", "factor", "distribution_rows", "announced", "bonus", "reserves",
    }
    if not required <= set(large.columns):
        raise ValueError(f"CN44 large table missing {sorted(required - set(large.columns))}")
    if share_change is not None:
        required_share = {"symbol", "date", "total_shares", "reason"}
        if not required_share <= set(share_change.columns):
            raise ValueError(f"share-change table missing {sorted(required_share - set(share_change.columns))}")
        share_change = share_change.copy()
        share_change["code"] = share_change.symbol.astype(str).str.zfill(6) + "." + share_change.exchange.astype(str).str.upper()
        share_change["date"] = share_change.date.astype(str).str.replace("-", "", regex=False).str[:8]
    if rights_issue is not None:
        required_rights = {"symbol", "exchange", "record_date", "pay_end", "list_date",
                           "ratio", "shares_before", "shares_after"}
        if not required_rights <= set(rights_issue.columns):
            raise ValueError(f"rights-issue table missing {sorted(required_rights - set(rights_issue.columns))}")
        rights_issue = rights_issue.copy()
        rights_issue["code"] = rights_issue.symbol.astype(str).str.zfill(6) + "." + rights_issue.exchange.astype(str).str.upper()
        for column in ("record_date", "pay_end", "list_date"):
            rights_issue[column] = pd.to_datetime(rights_issue[column], errors="coerce")
    rows = []
    for _, row in large.iterrows():
        share_rows = pd.DataFrame()
        if share_change is not None:
            share_rows = share_change[(share_change.code == row.symbol) & (share_change.date == str(row.day))]
        before = after = None
        ratio = None
        if len(share_rows):
            after = float(share_rows.iloc[0].total_shares)
            prior = share_change[(share_change.code == row.symbol) & (share_change.date < str(row.day))]
            if len(prior):
                before = float(prior.sort_values("date").iloc[-1].total_shares)
                ratio = after / before - 1 if before else None
        rights_rows = pd.DataFrame()
        if rights_issue is not None:
            event_day = pd.to_datetime(str(row.day), format="%Y%m%d", errors="coerce")
            rights_rows = rights_issue[
                (rights_issue.code == row.symbol)
                & (rights_issue.record_date <= event_day)
                & (rights_issue.pay_end <= event_day)
                & (event_day <= rights_issue.list_date)
            ]
        row = row.copy()
        row["share_change_rows"] = len(share_rows)
        row["share_change_reason"] = " | ".join(share_rows.reason.astype(str)) if len(share_rows) else ""
        row["rights_issue_rows"] = len(rights_rows)
        row["rights_issue_record_date"] = rights_rows.iloc[0].record_date.strftime("%Y-%m-%d") if len(rights_rows) else ""
        row["rights_issue_pay_end"] = rights_rows.iloc[0].pay_end.strftime("%Y-%m-%d") if len(rights_rows) else ""
        row["rights_issue_list_date"] = rights_rows.iloc[0].list_date.strftime("%Y-%m-%d") if len(rights_rows) else ""
        row["rights_issue_ratio"] = float(rights_rows.iloc[0].ratio) if len(rights_rows) else None
        row["rights_issue_shares_before"] = float(rights_rows.iloc[0].shares_before) if len(rights_rows) else None
        row["rights_issue_shares_after"] = float(rights_rows.iloc[0].shares_after) if len(rights_rows) else None
        row["rights_issue_share_ratio"] = (
            float(rights_rows.iloc[0].shares_after) / float(rights_rows.iloc[0].shares_before) - 1
            if len(rights_rows) and float(rights_rows.iloc[0].shares_before) else None
        )
        row["company_action_fact"] = bool(int(row.share_change_rows) or len(rights_rows))
        evidence_class, remaining = _classify(row)
        rows.append({
            "symbol": row.symbol,
            "day": str(row.day),
            "st": bool(row.st),
            "missing_days": int(row.missing_days),
            "full_day_halts": int(row.full_day_halts),
            "halt_coverage": (int(row.full_day_halts) / int(row.missing_days)) if int(row.missing_days) else 1.0,
            "factor_rows": int(row.factor_rows),
            "factor_matches_adj_factor": _same(row.factor, row.adj_factor),
            "distribution_rows": int(row.distribution_rows),
            "announced": row.announced if pd.notna(row.announced) else "",
            "split": float(row.split),
            "bonus": row.bonus if pd.notna(row.bonus) else "",
            "reserves": row.reserves if pd.notna(row.reserves) else "",
            "share_change_rows": int(row.share_change_rows),
            "share_change_reason": row.share_change_reason,
            "share_change_total_before": before,
            "share_change_total_after": after,
            "share_change_total_ratio": ratio,
            "rights_issue_rows": int(row.rights_issue_rows),
            "rights_issue_record_date": row.rights_issue_record_date,
            "rights_issue_pay_end": row.rights_issue_pay_end,
            "rights_issue_list_date": row.rights_issue_list_date,
            "rights_issue_ratio": row.rights_issue_ratio,
            "rights_issue_shares_before": row.rights_issue_shares_before,
            "rights_issue_shares_after": row.rights_issue_shares_after,
            "rights_issue_share_ratio": row.rights_issue_share_ratio,
            "company_action_fact": bool(row.company_action_fact),
            "evidence_class": evidence_class,
            "independent_explanation": False,
            "remaining_gap": remaining,
            "decision": "hold_blocked",
        })
    return pd.DataFrame(rows)


def build_affected(events: pd.DataFrame, held: pd.DataFrame) -> dict:
    missing = events[events.prev_close.isna()].copy()
    warnings = held[held.warn].copy()
    affected = warnings.drop_duplicates(["day", "symbol"])
    return {
        "missing_prior_price": missing.to_dict("records"),
        "held_warning_events": affected.to_dict("records"),
        "held_warning_accounts": warnings["group"].astype(str).str.cat(
            warnings[["capital", "scenario"]].astype(str).agg("/".join, axis=1), sep="/"
        ).unique().tolist() if not warnings.empty else [],
        "affected_event_count": int(len(affected)),
        "affected_account_count": int(len(warnings[["group", "capital", "scenario"]].drop_duplicates())) if not warnings.empty else 0,
    }


def run(root: Path = DEFAULT_ROOT, output: Path = DEFAULT_OUTPUT,
        share_change_path: Path = DEFAULT_SHARE_CHANGE,
        rights_issue_path: Path = DEFAULT_RIGHTS_ISSUE) -> dict:
    cn43_path = root / "cn43" / "events.csv"
    large_path = root / "cn44" / "large.csv"
    held_path = root / "cn44" / "held.csv"
    for path in (cn43_path, large_path, held_path):
        if not path.is_file():
            raise FileNotFoundError(path)
    events = pd.read_csv(cn43_path, dtype={"day": str, "prev_day": str})
    large = pd.read_csv(large_path)
    held = pd.read_csv(held_path)
    share_change = pd.read_parquet(share_change_path) if share_change_path.is_file() else None
    rights_issue = pd.read_parquet(rights_issue_path) if rights_issue_path.is_file() else None
    matrix = build_large(large, share_change, rights_issue)
    affected = build_affected(events, held)
    output.mkdir(parents=True, exist_ok=True)
    matrix_path = output / "large_event_matrix.csv"
    matrix.to_csv(matrix_path, index=False)
    detail_path = output / "affected_event_chain.json"
    detail_path.write_text(json.dumps(affected, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf8")
    summary = {
        "version": "route-b-corporate-action-matrix-v1",
        "read_only": True,
        "source_sha256": {str(path): _sha256(path) for path in (cn43_path, large_path, held_path)}
                          | ({str(share_change_path): _sha256(share_change_path)} if share_change is not None else {})
                          | ({str(rights_issue_path): _sha256(rights_issue_path)} if rights_issue is not None else {}),
        "large_events": int(len(matrix)),
        "evidence_classes": matrix.evidence_class.value_counts().to_dict(),
        "company_action_fact_rows": int(matrix.company_action_fact.sum()),
        "rights_issue_matches": int((matrix.rights_issue_rows > 0).sum()),
        "independent_explanations": int(matrix.independent_explanation.sum()),
        "missing_prior_price": int(len(affected["missing_prior_price"])),
        "affected_events": affected["affected_event_count"],
        "affected_accounts": affected["affected_account_count"],
        "matrix": str(matrix_path),
        "affected_chain": str(detail_path),
        "decision": "diagnostic evidence only; CN43/CN44 remain blocked and no event enters stock return research",
    }
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--share-change", type=Path, default=DEFAULT_SHARE_CHANGE)
    parser.add_argument("--rights-issue", type=Path, default=DEFAULT_RIGHTS_ISSUE)
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.output, args.share_change, args.rights_issue), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
