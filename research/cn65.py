"""CN65: replay CN61 with a documented non-subscription policy, never a retroactive credit."""
from . import cn61, lab, pool_clock
from .rights import ISSUES, RightsIssue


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
