"""Read-only CN14 status for the research workbench.

This module intentionally stays outside the CN14 source lock. It exposes the
locked journal state without changing the prospective signal implementation.
"""
from __future__ import annotations

from datetime import datetime

from . import forward


def status_payload(at: datetime | None = None) -> dict:
    stamp = at or forward.now()
    entries = forward.read_journal()
    current = stamp.strftime('%Y%m')
    missing = [month for month in forward.MONTHS if month < current and month not in entries]
    recorded = [
        {
            'month': month,
            'signal': entry['days'][0],
            'sealed': entry['sealed'],
            'sha256': entry['sha256'],
        }
        for month, entry in sorted(entries.items())
    ]
    return {
        'protocol': 'CN14',
        'months': list(forward.MONTHS),
        'current_month': current,
        'recorded': recorded,
        'recorded_count': len(recorded),
        'missing': missing,
        'complete': len(recorded) == len(forward.MONTHS),
        'read_only': True,
        'broker_order_submitted': False,
        'next_action': 'seal' if current in forward.MONTHS and current not in entries else 'status',
        'note': '前瞻档案只保存月末目标，不是成交、持仓或收益。漏月不可补录。',
    }
