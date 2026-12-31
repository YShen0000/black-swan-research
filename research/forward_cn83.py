"""CN83 prospective ETF targets.

This is a separate prospective protocol from the already locked CN14 rotation
observation.  It records only month-end targets generated from data visible at
the signal close; it never records future returns or submits orders.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

import pandas as pd

from . import cn83, forward, paper
from .freeze import ETFS, ROOT, digest

PROTOCOL = "CN83-FWD1"
LOCK = Path(__file__).with_name("CN83_FORWARD.lock.json")
MONTHS = forward.MONTHS
ZONE = ZoneInfo("Asia/Shanghai")
FIELDS = ("open", "close", "volume", "adj_factor")
TARGET_KEY = "CN83:MOM3_VOL12"


def now() -> datetime:
    return datetime.now(ZONE)


def fingerprint() -> str:
    locked = json.loads(LOCK.read_text(encoding="utf8"))
    actual = {name: digest(LOCK.with_name(name)) for name in locked}
    if locked != actual:
        raise ValueError("CN83 forward source lock mismatch")
    return digest(LOCK)


def checksum(record: dict) -> str:
    payload = json.dumps(record, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def check_window(stamp: datetime, signal: str) -> None:
    if (stamp.utcoffset() != stamp.astimezone(ZONE).utcoffset()
            or stamp.strftime("%Y%m%d") != signal
            or stamp.hour < 16
            or signal <= "20261215"
            or signal[:6] not in MONTHS):
        raise ValueError("Outside CN83 forward recording window")


def target(data: pd.DataFrame, days: list[str]) -> dict[str, float]:
    sessions = list(data.index.unique(level="day"))
    if (len(sessions) != 200 or len(days) != 3 or sessions[-1] != days[0]
            or tuple(data.columns) != FIELDS
            or not data.index.equals(pd.MultiIndex.from_product([sessions, sorted(ETFS)]))):
        raise ValueError("CN83 data cutoff or execution calendar mismatch")
    plans = cn83.plans(sessions + days[1:], data)
    return plans[TARGET_KEY][days[0]]


def read_journal() -> dict[str, dict]:
    version = fingerprint()
    entries: dict[str, dict] = {}
    previous = None
    for path in sorted((ROOT / "forward_cn83").glob("*.json")):
        entry = json.loads(path.read_text(encoding="utf8"))
        receipt = entry.pop("sha256")
        if (checksum(entry) != receipt or entry["previous"] != previous
                or entry["version"] != version or entry["protocol"] != PROTOCOL
                or entry["symbols"] != sorted(ETFS) or entry["fields"] != list(FIELDS)):
            raise ValueError(f"Broken {PROTOCOL} receipt or source chain: {path.name}")
        days = entry["days"]
        start = datetime.fromisoformat(entry["started"])
        sealed = datetime.fromisoformat(entry["sealed"])
        for stamp in (start, sealed):
            check_window(stamp, days[0])
        if path.stem != days[0][:6] or not start <= sealed <= now():
            raise ValueError(f"Invalid {PROTOCOL} recording time: {path.name}")
        index = pd.MultiIndex.from_product([entry["sessions"], sorted(ETFS)], names=["day", "symbol"])
        data = pd.DataFrame(entry["bars"], index=index, columns=FIELDS, dtype=float)
        if target(data, days) != entry["target"]:
            raise ValueError(f"{PROTOCOL} target cannot be reproduced: {path.name}")
        entries[path.stem] = dict(entry, sha256=receipt)
        previous = receipt
    return entries


def seal() -> None:
    started = now()
    signal = started.strftime("%Y%m%d")
    check_window(started, signal)
    version = fingerprint()
    entries = read_journal()
    month = signal[:6]
    if entries and month <= max(entries):
        raise FileExistsError(f"{PROTOCOL} month already recorded; cannot replace or backfill")
    data, days = paper.market_inputs(signal, month_end_only=True)
    if days[0] != signal:
        raise ValueError("FTShare did not confirm today as month-end")
    targets = target(data, days)
    record = dict(protocol=PROTOCOL, version=version,
                  previous=entries[max(entries)]["sha256"] if entries else None,
                  started=started.isoformat(), days=days,
                  sessions=list(data.index.unique(level="day")), symbols=sorted(ETFS),
                  fields=FIELDS, bars=data.to_numpy().tolist(), target=targets,
                  pandas=pd.__version__)
    folder = ROOT / "forward_cn83"
    folder.mkdir(parents=True, exist_ok=True)
    sealed = now()
    check_window(sealed, signal)
    if sealed < started or version != fingerprint():
        raise ValueError("Clock or code changed during recording")
    record["sealed"] = sealed.isoformat()
    record["sha256"] = checksum(record)
    with NamedTemporaryFile(mode="w", dir=folder, encoding="utf8") as temporary:
        json.dump(record, temporary, sort_keys=True, allow_nan=False)
        temporary.flush()
        os.fsync(temporary.fileno())
        check_window(now(), signal)
        os.link(temporary.name, folder / f"{month}.json")
    print(f"{PROTOCOL} {signal} · {record['sha256']}")


def status() -> dict:
    entries = read_journal()
    stamp = now()
    current = stamp.strftime("%Y%m")
    missing = [month for month in MONTHS if month < current and month not in entries]
    return {
        "protocol": PROTOCOL,
        "target_key": TARGET_KEY,
        "months": list(MONTHS),
        "current_month": current,
        "recorded": [
            {"month": month, "signal": entry["days"][0], "sealed": entry["sealed"],
             "sha256": entry["sha256"]}
            for month, entry in sorted(entries.items())
        ],
        "recorded_count": len(entries),
        "missing": missing,
        "complete": len(entries) == len(MONTHS),
        "read_only": True,
        "broker_order_submitted": False,
        "future_returns_recorded": False,
        "next_action": "preflight" if not missing and current in MONTHS and current not in entries else "status",
        "note": "CN83 前瞻档案只保存月末目标，不是成交、持仓或收益。漏月不可补录。",
    }


def render_status() -> None:
    report = status()
    rows = []
    for entry in report["recorded"]:
        rows.append(f"<tr><th>{escape(entry['signal'])}</th><td>{escape(entry['sealed'][11:19])}</td>"
                    f"<td><code>{escape(entry['sha256'][:12])}</code></td></tr>")
    folder = ROOT / "forward_cn83"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(
        "<!doctype html><meta charset='utf-8'><title>CN83 前瞻档案</title>"
        f"<h1>{PROTOCOL}</h1><p>已核验 {report['recorded_count']}/{len(MONTHS)} 个月末。</p>"
        "<table><tr><th>信号日</th><th>封存时间</th><th>摘要</th></tr>"
        + "".join(rows) + "</table>", encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seal", "status"))
    action = parser.parse_args().action
    if action == "seal":
        seal()
    else:
        render_status()
