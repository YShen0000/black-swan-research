"""Extract reviewable fields from archived official PDFs without admitting events."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

HERE = Path(__file__).resolve().parent
DEFAULT_INPUT = HERE / "output" / "route_b_official_verify" / "verified.csv"
DEFAULT_OUTPUT = HERE / "output" / "route_b_official_extract"
DATE_PATTERN = re.compile(r"(?:20\d{2})\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日")
CODE_PATTERN = re.compile(r"(?<!\d)(?:000|001|002|003|300|301|600|601|603|605|688)\d{3}(?!\d)")
RATIO_PATTERN = re.compile(r"每\s*10\s*股[^。；\n]{0,40}")
QUANTITY_PATTERN = re.compile(r"(?:共计|增加至|总股本[^。；\n]{0,20})(?:[^。；\n]{0,80})")
KEYWORDS = (
    ("restructuring", "重整"),
    ("capital_reserve_conversion", "资本公积"),
    ("ex_rights_reference_price", "除权"),
    ("share_conversion", "转增股本"),
    ("rights_issue", "配股"),
    ("dividend", "分红"),
)
EVENT_DATE_LABELS = (
    ("registration_date", "股权登记日"),
    ("ex_rights_date", "除权除息日"),
    ("listing_date", "转增股票上市日"),
    ("suspension_date", "停牌"),
    ("resumption_date", "复牌"),
)
RIGHTS_TERMS = (
    "不向原股东分配",
    "登记至中小股东证券账户",
    "无限售条件流通股",
    "转增股票上市",
)


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()


def _dates(text: str) -> list[str]:
    values = []
    for raw in DATE_PATTERN.findall(text):
        normalized = re.sub(r"\s+", "", raw).replace("年", "-").replace("月", "-").replace("日", "")
        parts = normalized.split("-")
        values.append(f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}")
    return list(dict.fromkeys(values))


def _snippets(text: str, keyword: str, limit: int = 2) -> list[str]:
    normalized = _normalize(text)
    snippets = []
    for match in re.finditer(re.escape(keyword), normalized):
        start = max(0, match.start() - 70)
        end = min(len(normalized), match.end() + 110)
        snippets.append(normalized[start:end])
        if len(snippets) >= limit:
            break
    return snippets


def _label_dates(text: str, label: str) -> list[str]:
    normalized = _normalize(text)
    values = []
    pattern = re.compile(re.escape(label) + r"[^。；]{0,100}?" + DATE_PATTERN.pattern)
    for match in pattern.finditer(normalized):
        values.extend(_dates(match.group(0)))
    return list(dict.fromkeys(values))


def extract_text(path: Path) -> tuple[str, int]:
    reader = PdfReader(str(path))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    if not text.strip():
        raise ValueError(f"PDF has no extractable text: {path}")
    return text, len(reader.pages)


def extract_record(row: pd.Series, root: Path) -> dict:
    body_path = Path(str(row.get("body_path", "")))
    if not body_path.is_file() and not body_path.is_absolute():
        body_path = root / body_path
    if not body_path.is_file():
        raise FileNotFoundError(f"archived PDF is missing: {body_path}")
    body = body_path.read_bytes()
    text, pages = extract_text(body_path)
    normalized = _normalize(text)
    event_types = [name for name, keyword in KEYWORDS if keyword in normalized]
    event_dates = {
        name: _label_dates(normalized, label)
        for name, label in EVENT_DATE_LABELS
        if _label_dates(normalized, label)
    }
    rights_snippets = {
        term: _snippets(normalized, term, limit=3)
        for term in RIGHTS_TERMS
        if term in normalized
    }
    return {
        "ann_url": str(row.get("ann_url", "")),
        "final_url": str(row.get("final_url", "")),
        "body_sha256": _hash(body),
        "body_path": str(body_path),
        "pages": pages,
        "text_sha256": _hash(text.encode("utf8")),
        "security_codes": sorted(set(CODE_PATTERN.findall(normalized))),
        "mentioned_dates": _dates(normalized),
        "keyword_hits": event_types,
        "document_event_dates": event_dates,
        "document_rights_snippets": rights_snippets,
        "title_excerpt": normalized[:260],
        "ratio_excerpts": list(dict.fromkeys(_normalize(value) for value in RATIO_PATTERN.findall(normalized)))[:5],
        "quantity_excerpts": list(dict.fromkeys(_normalize(value) for value in QUANTITY_PATTERN.findall(normalized)))[:8],
        "keyword_snippets": {keyword: _snippets(normalized, keyword) for _, keyword in KEYWORDS if keyword in normalized},
        "manual_review_required": True,
        "available_at": None,
        "decision": "evidence extraction only; no event timing, holder entitlement, settlement, or sellability is inferred",
    }


def run(input_path: Path = DEFAULT_INPUT, output: Path = DEFAULT_OUTPUT) -> dict:
    detail = pd.read_csv(input_path)
    required = {"status", "body_path", "body_sha256"}
    if not required.issubset(detail.columns):
        raise ValueError(f"verified input is missing columns: {sorted(required - set(detail.columns))}")
    verified = detail[detail.status.eq("verified_pdf")].copy()
    rows = [extract_record(row, input_path.parent) for _, row in verified.iterrows()]
    for row in rows:
        if row["body_sha256"] != verified.loc[verified.body_path.eq(row["body_path"]), "body_sha256"].iloc[0]:
            raise ValueError(f"archived PDF hash mismatch: {row['body_path']}")
    output.mkdir(parents=True, exist_ok=True)
    extracted = pd.DataFrame(rows)
    extracted.to_json(output / "extracted.json", orient="records", force_ascii=False, indent=2)
    extracted.to_csv(output / "extracted.csv", index=False)
    report = {
        "version": "route-b-official-extract-v1",
        "input": {"path": str(input_path), "sha256": _hash(input_path.read_bytes())},
        "rows": len(rows),
        "manual_review_required": len(rows),
        "fields_not_derived": ["available_at", "holder_entitlement", "settlement_date", "sellable_date"],
        "decision": "evidence extraction only; Route B Gate remains blocked",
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
