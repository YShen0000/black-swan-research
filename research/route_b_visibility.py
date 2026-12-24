"""Probe public archive captures for Route-B official PDFs.

This is a visibility supplement only.  An archive capture proves that the
archive saw a URL at a recorded time; it does not prove that the strategy,
FTShare, or a personal account could see or trade the event at that time.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_INPUT = HERE / "output" / "route_b_official_verify" / "verified.csv"
DEFAULT_OUTPUT = HERE / "output" / "route_b_visibility"
ARCHIVE_HOST = "web.archive.org"
FIELDS = ("timestamp", "original", "mimetype", "statuscode", "digest", "length")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def cdx_url(url: str) -> str:
    query = urllib.parse.urlencode({
        "url": url,
        "output": "json",
        "fl": ",".join(FIELDS),
        "filter": "statuscode:200",
        "limit": "20",
    })
    return f"https://{ARCHIVE_HOST}/cdx/search/cdx?{query}"


def _capture_rows(body: bytes) -> list[dict]:
    payload = json.loads(body)
    if not payload:
        return []
    if not isinstance(payload, list) or not isinstance(payload[0], list):
        raise ValueError("unexpected CDX response")
    columns = payload[0]
    if columns != list(FIELDS):
        raise ValueError("unexpected CDX fields")
    rows = []
    for values in payload[1:]:
        if len(values) != len(columns):
            raise ValueError("invalid CDX row")
        rows.append(dict(zip(columns, values)))
    return rows


def probe_url(url: str, opener=urllib.request.urlopen) -> dict:
    endpoint = cdx_url(url)
    base = dict(
        ann_url=url,
        archive_url=endpoint,
        checked_at=_now(),
        captures=[],
        earliest_capture_at=None,
        available_at=None,
    )
    request = urllib.request.Request(endpoint, headers={"User-Agent": "black-swan-research/route-b-visibility"})
    try:
        with opener(request, timeout=30) as response:
            rows = _capture_rows(response.read(2 * 1024 * 1024))
        base.update(status="capture_found" if rows else "no_capture", captures=rows)
        if rows:
            base["earliest_capture_at"] = min(row["timestamp"] for row in rows)
        return base
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        base.update(status="unresolved", reason=f"{type(exc).__name__}")
        return base


def run(input_path: Path = DEFAULT_INPUT, output: Path = DEFAULT_OUTPUT, opener=urllib.request.urlopen) -> dict:
    detail = pd.read_csv(input_path)
    required = {"ann_url", "status", "body_sha256"}
    if not required.issubset(detail.columns):
        raise ValueError(f"verified input is missing columns: {sorted(required - set(detail.columns))}")
    rows = [probe_url(row.ann_url, opener=opener)
            | {"body_sha256": row.body_sha256}
            for row in detail[detail.status.eq("verified_pdf")].itertuples()]
    output.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(rows)
    table.to_json(output / "visibility.json", orient="records", force_ascii=False, indent=2)
    table.to_csv(output / "visibility.csv", index=False)
    report = {
        "version": "route-b-visibility-v1",
        "input": {"path": str(input_path), "sha256": _hash(input_path.read_bytes())},
        "rows": len(rows),
        "capture_found": int(table.status.eq("capture_found").sum()) if not table.empty else 0,
        "no_capture": int(table.status.eq("no_capture").sum()) if not table.empty else 0,
        "unresolved": int(table.status.eq("unresolved").sum()) if not table.empty else 0,
        "available_at_rows": 0,
        "decision": "archive visibility supplement only; no strategy available_at or holder rights inferred",
    }
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(json.dumps(run(args.input, args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
