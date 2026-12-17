import unittest

import numpy as np
import pandas as pd

from . import risk_forecast
from .pool_risk_test import quote


class ForecastTest(unittest.TestCase):
    def test_short_window_can_exceed_budget_without_leaking_next_observation(self):
        bars = {day: {'fund': quote(100 + (day > 40)*4*(day % 2))} for day in range(61)}
        plan = {60: {'fund': .5}}
        expected = risk_forecast.predict(plan, bars)
        bars[61] = {'fund': quote(1)}
        pd.testing.assert_frame_equal(expected, risk_forecast.predict(plan, bars))
        self.assertGreater(expected.at[60, 'blend'], expected.at[60, 'slow'])
        self.assertGreater(expected.at[60, 'blend'], .1)

    def test_loss_and_zero_variance(self):
        inputs = pd.DataFrame([dict(slow=.1, blend=.2, constant=.2)])
        result = risk_forecast.losses(inputs).iloc[0]
        self.assertAlmostEqual(result.slow_loss, 3-np.log(4))
        self.assertAlmostEqual(result.blend_loss, 0.)
        self.assertAlmostEqual(result.slow_shortfall, .1)
        with self.assertRaises(ValueError):
            risk_forecast.losses(inputs.assign(constant=0.))

    def test_strict_gates_exclude_empty_and_partial_months(self):
        dates = pd.date_range('2018-01-31', '2026-11-30', freq='ME').strftime('%Y%m%d').tolist()+['20261215']
        labels = pd.DataFrame(dict(until=dates, symbols='fund', target=.5, forecast=.1, constant=.15))
        labels.loc[1, ['symbols', 'target', 'forecast', 'constant']] = ['', 0., 0., 0.]
        labels.loc[107, 'constant'] = np.nan
        predictions = labels[['symbols','target']].assign(slow=labels.forecast, blend=labels.forecast)
        report, rows = risk_forecast.evaluate(predictions, labels)
        self.assertEqual(len(rows), 106)
        self.assertIn('omit2020:loss', report['failed'])
        self.assertIn('early:absolute', report['failed'])
        predictions.loc[predictions.target.gt(0), 'blend'] = .15
        self.assertFalse(risk_forecast.evaluate(predictions, labels)[0]['failed'])
        with self.assertRaisesRegex(ValueError, 'CN52'):
            risk_forecast.evaluate(predictions, labels.iloc[::-1])
