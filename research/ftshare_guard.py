"""Persist FTShare rate-limit cooldowns without touching research artifacts."""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile


STATE_PATH = Path.home() / "Library" / "Caches" / "black-swan-research" / "ftshare_cooldown.json"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def active(path: Path = STATE_PATH, now: datetime | None = None) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf8"))
        until = datetime.fromisoformat(payload["retry_until"])
    except (OSError, TypeError, ValueError, json.JSONDecodeError, KeyError):
        return None
    current = now or _now()
    try:
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        if until <= current:
            return None
    except TypeError:
        return None
    result = dict(payload)
    result["retry_after_seconds"] = max(0, math.ceil((until - current).total_seconds()))
    return result


def record(path: Path, protocol: str, retry_after_seconds: int, reason: str,
           now: datetime | None = None) -> dict:
    current = now or _now()
    seconds = max(0, int(retry_after_seconds))
    payload = {
        "version": "ftshare-cooldown-v1",
        "protocol": protocol,
        "recorded_at": current.isoformat(),
        "retry_until": (current + timedelta(seconds=seconds)).isoformat(),
        "retry_after_seconds": seconds,
        "reason": reason,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        temporary = Path(stream.name)
    os.replace(temporary, path)
    return payload


def run(check, protocol: str, path: Path = STATE_PATH) -> dict:
    cooldown = active(path)
    if cooldown:
        return {
            "protocol": protocol,
            "status": "blocked",
            "reason": "本机 FTShare 冷却保护中，未发起请求",
            "read_only": True,
            "future_returns_recorded": False,
            "broker_order_submitted": False,
            "cooldown_guard": True,
            "cooldown_protocol": cooldown.get("protocol"),
            "recorded_at": cooldown.get("recorded_at"),
            "retry_until": cooldown.get("retry_until"),
            "retry_after_seconds": cooldown.get("retry_after_seconds"),
        }
    result = dict(check())
    retry_after = result.get("retry_after_seconds")
    if isinstance(retry_after, (int, float)) and retry_after > 0:
        try:
            record(path, protocol, int(retry_after), result.get("reason", "FTShare rate limit"))
        except OSError as error:
            result["cooldown_recorded"] = False
            result["cooldown_record_error"] = f"{type(error).__name__}: {error}"
        else:
            result["cooldown_recorded"] = True
            result["cooldown_path"] = str(path)
    return result
