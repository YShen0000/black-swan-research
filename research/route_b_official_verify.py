"""Verify Route-B official announcement URL responses without admitting events.

This is an evidence probe only.  It records the response and content hash for
allowlisted exchange domains; it never derives available_at or holder rights.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse

import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_INPUT = HERE / "output" / "route_b_official_candidates" / "candidates.csv"
DEFAULT_OUTPUT = HERE / "output" / "route_b_official_verify"
ALLOWED_DOMAINS = frozenset({"disc.static.szse.cn", "static.sse.com.cn", "www.sse.com.cn"})
MAX_BYTES = 16 * 1024 * 1024


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _error(url: str, status: str, reason: str) -> dict:
    return {
        "ann_url": url,
        "final_url": "",
        "http_status": None,
        "content_type": "",
        "bytes": 0,
        "body_sha256": "",
        "body_path": "",
        "is_pdf": False,
        "status": status,
        "reason": reason,
        "checked_at": _now(),
    }


def _archive_pdf(body: bytes, body_dir: Path, digest: str) -> str:
    body_dir.mkdir(parents=True, exist_ok=True)
    path = body_dir / f"{digest}.pdf"
    if not path.is_file():
        with NamedTemporaryFile("wb", dir=body_dir, delete=False) as temporary:
            temporary.write(body)
            temporary.flush()
            path_tmp = Path(temporary.name)
        path_tmp.replace(path)
    return str(path)


def verify_url(url: str, opener=urllib.request.urlopen, body_dir: Path | None = None) -> dict:
    parsed = urlparse(str(url))
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in ALLOWED_DOMAINS:
        return _error(str(url), "rejected", "domain is not allowlisted")
    request = urllib.request.Request(str(url), headers={"User-Agent": "black-swan-research/route-b-evidence"})
    try:
        with opener(request, timeout=30) as response:
            chunks = []
            total = 0
            while True:
                block = response.read(min(1024 * 1024, MAX_BYTES - total))
                if not block:
                    break
                chunks.append(block)
                total += len(block)
                if total >= MAX_BYTES:
                    return _error(str(url), "blocked", "response exceeds safety byte limit")
            body = b"".join(chunks)
            content_type = str(response.headers.get("Content-Type", ""))
            is_pdf = body.startswith(b"%PDF")
            status = "verified_pdf" if int(response.status) == 200 and is_pdf else "unresolved"
            reason = "" if status == "verified_pdf" else "HTTP response is not a verified PDF"
            digest = _hash(body)
            return {
                "ann_url": str(url),
                "final_url": str(getattr(response, "url", "")),
                "http_status": int(response.status),
                "content_type": content_type,
                "bytes": len(body),
                "body_sha256": digest,
                "body_path": _archive_pdf(body, body_dir, digest) if status == "verified_pdf" and body_dir else "",
                "is_pdf": is_pdf,
                "status": status,
                "reason": reason,
                "checked_at": _now(),
            }
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
        return _error(str(url), "unresolved", f"request failed: {type(exc).__name__}")


def verify(detail: pd.DataFrame, opener=urllib.request.urlopen, body_dir: Path | None = None) -> pd.DataFrame:
    if "ann_url" not in detail or "candidate" not in detail:
        raise ValueError("candidate input must contain ann_url and candidate")
    rows = []
    for url, candidate in detail[["ann_url", "candidate"]].drop_duplicates().itertuples(index=False):
        if not bool(candidate) or not isinstance(url, str) or not url:
            rows.append(_error("" if pd.isna(url) else str(url), "not_candidate", "no official URL candidate"))
        else:
            rows.append(verify_url(url, opener=opener, body_dir=body_dir))
    return pd.DataFrame(rows)


def run(input_path: Path = DEFAULT_INPUT, output: Path = DEFAULT_OUTPUT) -> dict:
    detail = pd.read_csv(input_path)
    output.mkdir(parents=True, exist_ok=True)
    result = verify(detail, body_dir=output / "pdf")
    result.to_csv(output / "verified.csv", index=False)
    report = {
        "version": "route-b-official-verify-v1",
        "input": {"path": str(input_path), "sha256": _hash(input_path.read_bytes())},
        "rows": int(len(result)),
        "verified_pdf": int(result.status.eq("verified_pdf").sum()),
        "archived_pdf": int(result.body_path.astype(bool).sum()),
        "unresolved": int(result.status.eq("unresolved").sum()),
        "rejected": int(result.status.eq("rejected").sum()),
        "decision": "evidence probe only; no available_at, holder entitlement, settlement, or sellability is derived",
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
