"""Extract reviewable fields from archived official PDFs without admitting events."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date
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
DAY = r"(20\d{2}年\d{1,2}月\d{1,2}日)"
EVENT_DATES = {
    "registration_date": r"股权登记日[为：:]" + DAY,
    "ex_rights_date": r"除权除息日(?:及上市日)?[为：:]" + DAY,
    "listing_date": r"(?:转增股[票本]|除权除息日及)上市日[为：:]" + DAY,
    "suspension_date": DAY + rf"(?:起至{DAY}|起)?，?(?:公司股票)?停牌",
    "resumption_date": DAY + r"(?:开市起)?复牌",
}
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
        try:
            values.append(date(*map(int, parts)).isoformat())
        except ValueError:
            continue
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


def document_dates(text: str) -> dict[str, list[str]]:
    compact = re.sub(r"\s+", "", text)
    result = {}
    for name, pattern in EVENT_DATES.items():
        dates = _dates(" ".join(match[1] for match in re.finditer(pattern, compact)))
        if dates:
            result[name] = dates
    return result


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
        "document_event_dates": document_dates(text),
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
        "version": "route-b-official-extract-v2",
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
