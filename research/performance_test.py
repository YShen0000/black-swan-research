import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import pandas as pd

from . import performance


class PerformanceTest(TestCase):
    def setUp(self):
        self.days = ['20200102', '20200103', '20200106', '20210104']
        self.daily = pd.DataFrame({'wealth': [100, 120, 90, 110], 'cash': [100, 60, 0, 110]}, index=self.days)
        performance._READ_CACHE = {}
        performance._RESULT_CACHE = {}

    def test_current_defensive_variants_are_registered_for_curve_replay(self):
        self.assertEqual(
            {key for key in performance.STRATEGIES if key.startswith('CN75:') or key.startswith('CN76:')},
            {'CN75:R1', 'CN76:EQ25', 'CN76:EQ50', 'CN76:EQ75', 'CN76:GATE50'},
        )

    def test_sources_reuses_hashes_until_file_metadata_changes(self):
        performance._SOURCE_SIGNATURE = None
        performance._SOURCE_HASHES = None
        with mock.patch.object(performance, 'digest', wraps=performance.digest) as digest:
            first = performance.sources()
            calls = digest.call_count
            second = performance.sources()
        self.assertEqual(first, second)
        self.assertGreater(calls, 0)
        self.assertEqual(digest.call_count, calls)

    def test_daily_path_includes_opening_cash_and_intermediate_loss(self):
        row = performance.account(self.days, 100, self.daily)
        self.assertEqual(row['nav'], [1, 1.2, .9, 1.1])
        self.assertAlmostEqual(row['dd'], .25)
        self.assertAlmostEqual(row['cagr'], 1.1**(365.25/368)-1)
        self.assertAlmostEqual(row['exposure'], .5)
        with self.assertRaises(ValueError):
            performance.account(self.days, 100, self.daily, [row['cagr'], .1, .5])

    def test_classified_exposure_is_saved_when_holdings_are_available(self):
        daily = pd.DataFrame({'wealth': [100., 100.], 'cash': [100., 10.]},
                             index=['20200102', '20200103'])
        holdings = pd.DataFrame({
            'day': ['20200103', '20200103'],
            'symbol': ['518880.SH', '511010.SH'],
            'value': [45., 45.],
        })
        row = performance.account(daily.index.tolist(), 100, daily, holdings=holdings)
        self.assertEqual(row['exposure_status'], 'classified')
        self.assertAlmostEqual(row['stock_exposure'], 0.)
        self.assertAlmostEqual(row['gold_exposure'], .45)
        self.assertAlmostEqual(row['bond_exposure'], .45)
        self.assertAlmostEqual(row['cash_exposure'], .1)
        self.assertEqual(len(row['exposure_series']['gold']), len(daily))

    def test_reject_gaps_wrong_principal_and_bad_marks(self):
        for daily in (self.daily.iloc[1:], self.daily.iloc[::-1], self.daily * 2,
                      self.daily.replace(90, float('nan')), self.daily.replace(60, -1)):
            with self.assertRaises(ValueError):
                performance.account(self.days, 100, daily)

    def test_reject_stale_corrupt_or_mislabelled_book(self):
        with TemporaryDirectory() as folder, mock.patch.object(performance, 'STORE', Path(folder)), \
                mock.patch.object(performance, 'sources', return_value={'asset': 'v1'}):
            path = Path(folder)/'10000-base.json'
            payload = dict(capital=10000, scenario='base', sources={'asset': 'v1'})
            for changes in ({}, {'capital': 100000}, {'scenario': 'stress'}, {'sources': {'asset': 'v2'}}):
                item = {**payload, **changes}
                path.write_text(json.dumps(dict(payload=item, sha256=performance.checksum(item))))
                if not changes:
                    self.assertEqual(performance.read(10000, 'base'), payload)
                    path.write_text(json.dumps(dict(payload=item, sha256='bad')))
                with self.assertRaises(ValueError):
                    performance.read(10000, 'base')

    def test_read_reuses_only_validated_payload_until_inputs_change(self):
        with TemporaryDirectory() as folder, mock.patch.object(performance, 'STORE', Path(folder)), \
                mock.patch.object(performance, 'sources', return_value={'asset': 'v1'}), \
                mock.patch.object(performance, 'checksum', wraps=performance.checksum) as checksum:
            path = Path(folder)/'10000-base.json'
            payload = dict(capital=10000, scenario='base', sources={'asset': 'v1'})
            path.write_text(json.dumps(dict(payload=payload, sha256=performance.checksum(payload))))
            self.assertEqual(performance.read(10000, 'base'), payload)
            first_calls = checksum.call_count
            self.assertEqual(performance.read(10000, 'base'), payload)
            self.assertEqual(checksum.call_count, first_calls)
            with mock.patch.object(performance, 'sources', return_value={'asset': 'v2'}), \
                    self.assertRaises(ValueError):
                performance.read(10000, 'base')

    def test_coverage_maps_valid_curves_and_missing_reasons(self):
        payload = {
            'strategies': {'CN46:P0': ['', '']},
            'accounts': {'CN46:P0': {'benchmark': 'CN60:B'}, 'CN60:B': {}},
        }
        registry = [
            {'id': 'CN46', 'status': 'candidate', 'performance_keys': ['CN46:P0'], 'benchmark': 'CN60:B'},
            {'id': 'CN30', 'status': 'blocked'},
        ]
        with mock.patch.object(performance, 'STRATEGIES', {'CN46:P0': ['', '']}), \
                mock.patch.object(performance, 'read', return_value=payload):
            rows = performance.coverage(registry)
        self.assertEqual(rows[0], {
            'id': 'CN46',
            'status': 'candidate',
            'curve_available': True,
            'performance_keys': ['CN46:P0'],
            'benchmark_keys': ['CN60:B'],
            'reason': '逐日净值已生成，benchmark 已绑定并通过校验',
        })
        self.assertFalse(rows[1]['curve_available'])
        self.assertEqual(rows[1]['performance_keys'], [])
        self.assertEqual(rows[1]['benchmark_keys'], [])
        self.assertIn('受阻', rows[1]['reason'])

    def test_coverage_keeps_legacy_curve_families_visible(self):
        payload = {
            'accounts': {'CN21:V': {'benchmark': 'CN60:B'}, 'CN60:B': {}},
        }
        registry = [{'id': 'CN46', 'status': 'candidate'}]
        with mock.patch.object(performance, 'STRATEGIES', {
                'CN21:V': ['', ''], 'CN46:P0': ['', '']}), \
                mock.patch.object(performance, 'read', return_value=payload):
            rows = performance.coverage(registry)
        legacy = next(row for row in rows if row['id'] == 'CN21')
        self.assertEqual(legacy['status'], 'legacy_unregistered')
        self.assertTrue(legacy['curve_available'])
        self.assertIn('尚未登记', legacy['reason'])

    def test_coverage_requires_all_capital_and_scenario_caches(self):
        payload = {
            'accounts': {'CN21:V': {'benchmark': 'CN60:B'}, 'CN60:B': {}},
        }
        registry = [{'id': 'CN21', 'status': 'candidate', 'performance_keys': ['CN21:V'],
                     'benchmark': 'CN60:B'}]
        with mock.patch.object(performance, 'STRATEGIES', {'CN21:V': ['', '']}), \
                mock.patch.object(performance, 'read', side_effect=[payload, payload, ValueError('missing')]):
            rows = performance.coverage(registry)
        self.assertFalse(rows[0]['curve_available'])
        self.assertIn('净值文件缺失', rows[0]['reason'])

    def test_cache_status_reports_missing_and_valid_files(self):
        with TemporaryDirectory() as folder, mock.patch.object(performance, 'STORE', Path(folder)), \
                mock.patch.object(performance, 'read', return_value={}):
            status = performance.cache_status()
            self.assertEqual(len(status['files']), len(performance.lab.CAPITALS) * len(performance.SCENARIOS))
            self.assertFalse(status['ready'])
            for row in status['files']:
                (Path(folder)/row['file']).write_text('{}')
            status = performance.cache_status()
            self.assertTrue(status['ready'])
            self.assertTrue(all(row['valid'] for row in status['files']))

    def test_cache_status_uses_manifest_only_until_a_cache_file_changes(self):
        with TemporaryDirectory() as folder, mock.patch.object(performance, 'STORE', Path(folder)), \
                mock.patch.object(performance, 'sources', return_value={'asset': 'v1'}), \
                mock.patch.object(performance, 'read', side_effect=AssertionError('manifest was not used')):
            for _, _, path in performance._cache_paths():
                path.write_text('{}')
            performance._write_status_manifest({'asset': 'v1'})
            status = performance.cache_status()
            self.assertTrue(status['ready'])
            self.assertTrue(all(row['valid'] for row in status['files']))

        with TemporaryDirectory() as folder, mock.patch.object(performance, 'STORE', Path(folder)), \
                mock.patch.object(performance, 'sources', return_value={'asset': 'v1'}), \
                mock.patch.object(performance, 'read', return_value={}):
            store = Path(folder)
            for _, _, path in performance._cache_paths():
                path.write_text('{}')
            performance._write_status_manifest({'asset': 'v1'})
            (store/'10000-base.json').write_text('{"changed": true}')
            status = performance.cache_status()
            self.assertTrue(status['ready'])

    def test_build_skips_full_replay_when_manifest_is_current(self):
        with TemporaryDirectory() as folder, mock.patch.object(performance, 'STORE', Path(folder)), \
                mock.patch.object(performance, 'sources', return_value={'asset': 'v1'}), \
                mock.patch.object(performance, 'references', side_effect=AssertionError('replay was not skipped')):
            for _, _, path in performance._cache_paths():
                path.write_text('{}')
            performance._write_status_manifest({'asset': 'v1'})
            self.assertFalse(performance.build())

    def test_result_contract_aligns_strategy_and_benchmark_series(self):
        payload = {
            'capital': 10000,
            'scenario': 'base',
            'days': ['20200102', '20200103', '20200106'],
            'sources': {'prices': 'v1'},
            'strategies': {'CN46:P0': ['波动预算', '对照']},
            'accounts': {
                'CN46:P0': {
                    'benchmark': 'CN60:B', 'start': '20200103', 'cagr': .1,
                    'dd': .2, 'exposure': .5, 'nav': [1., 1.1],
                },
                'CN60:B': {
                    'start': '20200103', 'cagr': .2, 'dd': .1,
                    'exposure': 1., 'nav': [1., 1.2],
                },
            },
        }
        with mock.patch.object(performance, 'read', return_value=payload):
            result = performance.result_contract(10000, 'base')
            repeat = performance.result_contract(10000, 'base')
        self.assertIs(result, repeat)
        self.assertEqual(result['contract'], 'strategy-results-v1')
        self.assertEqual(result['benchmark_keys'], ['CN60:B'])
        self.assertEqual(result['records'][0]['series']['days'], ['20200103', '20200106'])
        self.assertAlmostEqual(result['records'][0]['metrics']['relative_final_nav'], -.1)
        self.assertEqual(result['records'][0]['registry']['branch'], 'risk')
        self.assertIn('decision', result['records'][0]['registry'])
        self.assertFalse(result['future_returns_recorded'])

    def test_result_contract_rejects_unaligned_benchmark(self):
        payload = {
            'days': ['20200102', '20200103'],
            'sources': {},
            'strategies': {'CN46:P0': ['波动预算', '对照']},
            'accounts': {
                'CN46:P0': {'benchmark': 'CN60:B', 'start': '20200102', 'cagr': 0, 'dd': 0, 'exposure': 0, 'nav': [1., 1.]},
                'CN60:B': {'start': '20200103', 'nav': [1.], 'cagr': 0, 'dd': 0, 'exposure': 1.},
            },
        }
        with mock.patch.object(performance, 'read', return_value=payload), self.assertRaises(ValueError):
            performance.result_contract(10000, 'base')
