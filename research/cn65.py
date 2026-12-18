"""CN65: replay CN61 with a documented non-subscription policy, never a retroactive credit."""
from dataclasses import dataclass

from . import cn61, lab, pool_clock


@dataclass(frozen=True)
class RightsIssue:
    symbol: str
    announced: str
    record: str
    payment_start: str
    payment_end: str
    ex_day: str
    offer_per_share: float
    subscription_price: float
    prior_close: float
    factor: float
    policy: str = 'no subscription, no transfer, no credit'

    def validate(self, bars, calendar):
        period = [day for day in calendar if self.record <= day <= self.ex_day]
        if not (self.announced < self.record < self.payment_start <= self.payment_end < self.ex_day):
            raise ValueError('Invalid rights chronology')
        if (len(period) != 8 or period[0] != self.record or period[1] != self.payment_start
                or period[5] != self.payment_end or period[-1] != self.ex_day):
            raise ValueError('Rights calendar mismatch')
        if any(self.symbol in bars[day] for day in period[1:-1]):
            raise ValueError('Unexpected quote during rights suspension')
        prior = bars[self.record][self.symbol]
        event = bars[self.ex_day][self.symbol]
        if (prior.suspended or event.suspended or prior.close != self.prior_close or event.adj_factor != self.factor
                or event.dividend != 0 or event.split != 0):
            raise ValueError('Rights event differs from frozen evidence')
        return prior.close, event.adj_factor

    def account(self, holdings, orders, days):
        period = [day for day in days if self.record <= day <= self.ex_day]
        balances = holdings.loc[holdings.symbol == self.symbol].set_index('day').qty.reindex(period, fill_value=0)
        quantity = int(balances.at[self.record])
        fills = orders.loc[(orders.symbol == self.symbol) & (orders.day == self.ex_day), 'qty'].sum()
        if not balances.iloc[:-1].eq(quantity).all() or balances.at[self.ex_day] != quantity + fills:
            raise ValueError('Unexpected rights credit or position change')
        prefix = self.symbol[:6]
        return {prefix + '_record_qty': quantity, prefix + '_ex_fills': int(fills),
                prefix + '_ex_close_qty': int(balances.at[self.ex_day])}


ISSUES = (
    RightsIssue('600030.SH', '20220114', '20220118', '20220119', '20220125', '20220127', .15, 14.43, 25.70, 1.0598),
    RightsIssue('601108.SH', '20220328', '20220330', '20220331', '20220408', '20220412', .30, 6.80, 8.48, 1.0476),
)


def audit(*, inputs=cn61.load_execution_inputs):
    results, _, extra = cn61.run(rights=ISSUES, inputs=inputs)
    report = extra['report']
    report['sources'] = lab.SNAPSHOT
    report['held_paths'] = {issue.symbol: int(results[issue.symbol[:6] + '_record_qty'].gt(0).sum())
                            for issue in ISSUES}
    required = ['cagr', 'max_dd', 'early_cagr', 'late_cagr', 'ex2020_cagr']
    if (len(results) != len(cn61.CAPITALS) * len(cn61.METHODS) * len(cn61.SCENARIOS)
            or results.duplicated(['method', 'capital', 'scenario']).any() or results[required].isna().any().any()):
        raise ValueError('Incomplete CN65 evaluation')
    report['passed_by_method'] = {
        method: all(row['passed'] for row in report['gate'] if row['method'] == method)
        for method in cn61.METHODS if method != cn61.BASELINE
    }
    return report, results


if __name__ == '__main__':
    print(pool_clock.archive('cn65', audit)['passed_by_method'])
