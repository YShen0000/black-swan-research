"""Read-only CN14 seal preflight.

The preflight never seals a signal, writes a file, records a return, or submits
an order. It only checks whether the current clock and FTShare calendar permit
the already locked CN14 command to run.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta

from . import forward, ftshare_guard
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
        'protocol': 'CN14-preflight-v1',
        'status': status,
        'reason': reason,
        'read_only': True,
        'future_returns_recorded': False,
        'broker_order_submitted': False,
        **details,
    }


def check(at: datetime | None = None, calendar: list[str] | None = None) -> dict:
    """Return ``ready``, ``wait``, ``already_sealed`` or ``blocked``.

    ``calendar`` is injectable for deterministic tests; production calls use
    FTShare's trading calendar and never use prices after the current day.
    """
    stamp = at or forward.now()
    current = stamp.strftime('%Y%m')
    if current not in forward.MONTHS:
        return _result('blocked', '当前月份不在 CN14 固定观察窗口内', current_month=current)
    try:
        version = forward.fingerprint()
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return _result('blocked', f'源代码锁校验失败：{type(error).__name__}: {error}')
    try:
        entries = forward.read_journal()
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        return _result('blocked', f'前瞻日志损坏：{type(error).__name__}: {error}', version=version)
    if current in entries:
        return _result('already_sealed', '本月已经封存，禁止覆盖或重复封存', current_month=current,
                       version=version)
    missing = [month for month in forward.MONTHS if month < current and month not in entries]
    if missing:
        return _result('blocked', '存在漏月，CN14 规则禁止补录', missing=missing, version=version)
    if stamp.hour < 16:
        return _result('wait', '尚未进入上海时间 16:00 后的封存窗口',
                       estimated_window=(
                           f'{_last_weekday(stamp.year, stamp.month).isoformat()} '
                           '16:00 Asia/Shanghai'
                       ), version=version)
    try:
        days = calendar if calendar is not None else _calendar_from_ftshare(stamp)
    except (ImportError, OSError, KeyError, ValueError, TypeError) as error:
        return _result('blocked', f'无法核验 FTShare 交易日历：{type(error).__name__}: {error}', version=version)
    if days != sorted(set(days)):
        return _result('blocked', 'FTShare 交易日历未按唯一升序返回', version=version)
    today = stamp.strftime('%Y%m%d')
    completed = [day for day in days if day <= today]
    if today not in completed:
        return _result('wait', '当前日期尚未被 FTShare 标记为交易日', version=version)
    signal = max((day for day, following in zip(days, days[1:])
                  if day <= today and day[:6] != following[:6]), default=None)
    if signal != today:
        return _result('wait', '今天不是 FTShare 确认的本月最后交易日', current_day=today,
                       confirmed_signal=signal, version=version)
    following = [day for day in days if day >= signal][:3]
    if len(following) != 3 or following[0] != signal:
        return _result('blocked', '无法核验信号日后的两个交易日', current_day=today,
                       version=version)
    return _result('ready', '满足 CN14 封存前置条件；仍需人工运行 seal 命令',
                   current_day=today, confirmed_signal=signal, execution_days=following,
                   version=version)


def guarded_check(at: datetime | None = None, calendar: list[str] | None = None) -> dict:
    if calendar is not None:
        return check(at, calendar)
    return ftshare_guard.run(lambda: check(at), 'CN14-preflight-v1')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--at', help='只读演练时间，必须带时区，例如 2026-12-31T16:30:00+08:00')
    args = parser.parse_args()
    stamp = datetime.fromisoformat(args.at).astimezone(forward.ZONE) if args.at else None
    if stamp is not None and stamp.tzinfo is None:
        parser.error('--at 必须包含时区偏移')
    print(json.dumps(guarded_check(stamp), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
