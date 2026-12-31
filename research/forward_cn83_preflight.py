"""Read-only preflight for the CN83 prospective protocol."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta

from ftshare.exceptions import FtshareError

from . import forward_cn83, ftshare_guard
from .forward_status import _last_weekday


def _calendar_from_ftshare(stamp: datetime) -> list[str]:
    import ftshare

    begin = stamp.replace(day=1).strftime('%Y%m%d')
    end = (stamp.date() + timedelta(days=20)).strftime('%Y%m%d')
    api = ftshare.market_api(timeout=45)
    payload = api.trading_calendar(market='cn', start_date=begin, end_date=end, raw=True)
    return list(map(str, payload['data']['trade_dates']))


def _result(status: str, reason: str, **details) -> dict:
    return {
        'protocol': 'CN83-FWD1-preflight-v1',
        'status': status,
        'reason': reason,
        'read_only': True,
        'future_returns_recorded': False,
        'broker_order_submitted': False,
        **details,
    }


def _retry_details(error: Exception) -> dict:
    try:
        payload = json.loads(getattr(error, 'response_text', ''))
        retry_after = payload.get('data', {}).get('retry_after')
    except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
        return {}
    if isinstance(retry_after, (int, float)) and retry_after >= 0:
        return {'retry_after_seconds': int(retry_after)}
    return {}


def check(at: datetime | None = None, calendar: list[str] | None = None) -> dict:
    stamp = at or forward_cn83.now()
    current = stamp.strftime('%Y%m')
    if current not in forward_cn83.MONTHS:
        return _result('blocked', '当前月份不在 CN83 固定观察窗口内', current_month=current)
    try:
        version = forward_cn83.fingerprint()
        entries = forward_cn83.read_journal()
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return _result('blocked', f'源码锁或前瞻日志校验失败：{type(error).__name__}: {error}')
    if current in entries:
        return _result('already_sealed', '本月已经封存，禁止覆盖或重复封存', current_month=current, version=version)
    missing = [month for month in forward_cn83.MONTHS if month < current and month not in entries]
    if missing:
        return _result('blocked', '存在漏月，CN83 前瞻规则禁止补录', missing=missing, version=version)
    if stamp.hour < 16:
        return _result('wait', '尚未进入上海时间 16:00 后的封存窗口', estimated_window=(
            f'{_last_weekday(stamp.year, stamp.month).isoformat()} 16:00 Asia/Shanghai'), version=version)
    try:
        days = calendar if calendar is not None else _calendar_from_ftshare(stamp)
    except (FtshareError, ImportError, OSError, KeyError, ValueError, TypeError) as error:
        return _result('blocked', f'无法核验 FTShare 交易日历：{type(error).__name__}: {error}',
                       version=version, **_retry_details(error))
    if days != sorted(set(days)):
        return _result('blocked', 'FTShare 交易日历未按唯一升序返回', version=version)
    today = stamp.strftime('%Y%m%d')
    if today not in days:
        return _result('wait', '当前日期尚未被 FTShare 标记为交易日', version=version)
    signal = max((day for day, following in zip(days, days[1:])
                  if day <= today and day[:6] != following[:6]), default=None)
    if signal != today:
        return _result('wait', '今天不是 FTShare 确认的本月最后交易日', current_day=today,
                       confirmed_signal=signal, version=version)
    execution_days = [day for day in days if day >= signal][:3]
    if len(execution_days) != 3 or execution_days[0] != signal:
        return _result('blocked', '无法核验信号日后的两个交易日', current_day=today, version=version)
    return _result('ready', '满足 CN83 封存前置条件；仍需人工运行 seal 命令',
                   current_day=today, confirmed_signal=signal, execution_days=execution_days,
                   version=version)


def guarded_check(at: datetime | None = None, calendar: list[str] | None = None) -> dict:
    if calendar is not None:
        return check(at, calendar)
    return ftshare_guard.run(lambda: check(at), 'CN83-FWD1-preflight-v1')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--at', help='只读演练时间，必须带时区，例如 2026-12-31T16:30:00+08:00')
    args = parser.parse_args()
    stamp = datetime.fromisoformat(args.at).astimezone(forward_cn83.ZONE) if args.at else None
    if stamp is not None and stamp.tzinfo is None:
        parser.error('--at 必须包含时区偏移')
    print(json.dumps(guarded_check(stamp), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
