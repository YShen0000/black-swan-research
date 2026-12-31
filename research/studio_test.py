import gzip
import hashlib
import json
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from . import forward_status, studio as studio_module
from .studio import (capital_adaptive_diagnostic, candidate_etf_diagnostic, paper_index_targets,
                     paper_targets, research_runs, route_a_status, _json_safe, _state_response,
                     _performance_body, _strategy_result_body)

from .studio import _response_body


class DashboardMarkupTest(unittest.TestCase):
    def test_strategy_result_body_reuses_serialized_contract(self):
        server = SimpleNamespace(strategy_result_http_cache={})
        contract = {'contract': 'strategy-results-v1', 'records': []}
        with mock.patch.object(studio_module.performance, 'result_contract',
                               side_effect=[contract, contract, {'contract': 'strategy-results-v1', 'records': []}]) as result_contract:
            first = _strategy_result_body(server, 10000, 'base')
            second = _strategy_result_body(server, 10000, 'base')
            third = _strategy_result_body(server, 10000, 'base')
        self.assertIs(first, second)
        self.assertIsNot(second, third)
        self.assertEqual(result_contract.call_count, 3)

    def test_performance_body_reuses_serialized_payload(self):
        server = SimpleNamespace(performance_http_cache={})
        payload = {'accounts': {'CN46:P0': {'nav': [1.0]}}}
        with mock.patch.object(studio_module.performance, 'read',
                               side_effect=[payload, payload, {'accounts': {}}]) as read:
            first = _performance_body(server, 10000, 'base')
            second = _performance_body(server, 10000, 'base')
            third = _performance_body(server, 10000, 'base')
        self.assertIs(first, second)
        self.assertIsNot(second, third)
        self.assertEqual(read.call_count, 3)

    def test_state_response_reuses_serialized_snapshot_until_control_plane_changes(self):
        server = SimpleNamespace(state_payload={'items': list(range(100))})
        fresh = {
            'current_hash': 'a', 'stale': False, 'loaded_at': 'now',
            'loaded_hash': 'a', 'read_only': True, 'message': 'ok',
        }
        stale = {**fresh, 'current_hash': 'b', 'stale': True, 'message': 'restart'}
        with mock.patch.object(studio_module, 'control_plane_status', side_effect=[fresh, fresh, stale]):
            first = _state_response(server)
            second = _state_response(server)
            third = _state_response(server)
        self.assertIs(first, second)
        self.assertIsNot(second, third)
        self.assertEqual(json.loads(first)['control_plane']['stale'], False)
        self.assertEqual(json.loads(third)['control_plane']['stale'], True)

    def test_large_json_response_compresses_only_when_negotiated(self):
        raw = b'quoted data ' * 2000
        compressed, used = _response_body(raw, 'application/json', 'br, gzip')
        self.assertTrue(used)
        self.assertLess(len(compressed), len(raw))
        self.assertEqual(gzip.decompress(compressed), raw)
        plain, used = _response_body(raw, 'application/json', '')
        self.assertFalse(used)
        self.assertEqual(plain, raw)

    def test_dashboard_serializes_missing_numeric_evidence_as_json_null(self):
        payload = _json_safe({'missing': float('nan'), 'nested': [float('inf'), 1.5]})
        self.assertEqual(payload, {'missing': None, 'nested': [None, 1.5]})
        json.dumps(payload, allow_nan=False)

    def test_research_runs_are_audit_only_and_keep_invalid_receipts(self):
        report = research_runs()
        self.assertEqual(report['version'], 'research-runs-v1')
        self.assertTrue(report['read_only'])
        self.assertFalse(report['formal_strategy'])
        self.assertFalse(report['future_returns_recorded'])
        self.assertFalse(report['promotion_allowed'])
        self.assertTrue(report['runs'])
        self.assertTrue(report['latest_runs'])
        self.assertEqual(sum(row.get('latest_verified', False) for row in report['runs']), len(report['latest_runs']))
        self.assertEqual(report['historical_count'], len(report['runs']) - len(report['latest_runs']))
        self.assertTrue(all('status' in row for row in report['runs']))
        self.assertTrue(all('CAGR' not in row and 'max_drawdown' not in row for row in report['runs']))
        cn120 = [row for row in report['runs'] if row.get('experiment_id') == 'CN120']
        if cn120:
            self.assertTrue(all(row.get('registry_status') == 'audited' for row in cn120))
            self.assertTrue(all('receipt_registry_status' in row for row in cn120))

    def test_dashboard_exposes_research_runs_api(self):
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        self.assertIn("self.path == '/api/research-runs'", studio)
        self.assertIn('research_runs=server.research_runs', studio)
        self.assertIn('id="researchRuns"', html)
        self.assertIn("api('/api/research-runs')", html)
        self.assertIn('不代表策略表现', html)

    def test_dashboard_links_external_source_decisions(self):
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        self.assertIn("'/external-sources': HERE/'EXTERNAL_SOURCES.md'", studio)
        self.assertIn('href="/external-sources"', html)

    def test_overview_chart_has_scoped_cursor_and_guide(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        self.assertIn('id="overviewCursor"', html)
        self.assertIn("'overviewPlot', 'overviewCursor'", html)
        self.assertIn("target.querySelector('#guide')", html)
        self.assertIn('targetId, cursorId)', html)

    def test_paper_targets_are_read_only_and_capital_complete(self):
        report = paper_targets()
        self.assertTrue(report['read_only'])
        self.assertFalse(report['broker_order_submitted'])
        self.assertEqual(len(report['targets']), 6)
        self.assertEqual({row['capital'] for row in report['targets']}, {10000, 100000, 1000000})
        self.assertEqual({row['policy'] for row in report['targets']}, {'P0', 'P3'})
        self.assertTrue(all(row['reason_code'] and row['reason'] for row in report['targets']))

    def test_paper_targets_have_stable_read_only_link_metadata(self):
        paper_targets.cache_clear()
        paper_index_targets.cache_clear()
        first = paper_targets()
        first_index = paper_index_targets()
        paper_targets.cache_clear()
        paper_index_targets.cache_clear()
        second = paper_targets()
        second_index = paper_index_targets()

        for report, repeat in ((first, second), (first_index, second_index)):
            self.assertEqual(report['asof'], report['snapshot'])
            self.assertEqual(report['freshness'], 'frozen')
            self.assertRegex(report['generated_at'], r'^\d{4}-\d{2}-\d{2}T')
            self.assertRegex(report['source_hash'], r'^[0-9a-f]{64}$')
            self.assertEqual(report['source_hash'], repeat['source_hash'])
            for row, repeated in zip(report['targets'], repeat['targets'], strict=True):
                self.assertRegex(row['target_id'], r'^(etf|index):[0-9a-f]{64}$')
                self.assertEqual(row['target_id'], repeated['target_id'])
                for field in ('capital', 'policy', 'signal', 'execution', 'weights',
                              'cash_weight', 'rows'):
                    self.assertEqual(row[field], repeated[field])

    def test_home_renders_paper_target_card_and_api_fallback(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        self.assertIn('id="paperTargets"', html)
        self.assertIn("api('/api/paper-targets')", html)
        self.assertIn('A 线纸面目标', html)
        self.assertIn('broker_order_submitted', (Path(__file__).with_name('studio.py')).read_text(encoding='utf8'))
        self.assertIn('纸面目标不可用', html)

    def test_paper_index_targets_are_read_only_and_capital_complete(self):
        report = paper_index_targets()
        self.assertTrue(report['read_only'])
        self.assertFalse(report['broker_order_submitted'])
        self.assertEqual(len(report['targets']), 15)
        self.assertEqual({row['capital'] for row in report['targets']}, {10000, 100000, 1000000})
        self.assertEqual({row['policy'] for row in report['targets']}, {'B', 'T', 'CT', 'S', 'VP'})
        self.assertIn('volume_proxy_boundary', report)
        self.assertTrue(all(row['reason_code'] and row['reason'] and row['policy_rule'] for row in report['targets']))

    def test_paper_target_builders_reuse_frozen_snapshot_results(self):
        paper_targets.cache_clear()
        paper_index_targets.cache_clear()
        paper_targets()
        paper_targets()
        paper_index_targets()
        paper_index_targets()
        self.assertEqual(paper_targets.cache_info().hits, 1)
        self.assertEqual(paper_index_targets.cache_info().hits, 1)

    def test_home_renders_index_paper_target_card_and_api(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="paperIndexTargets"', html)
        self.assertIn("api('/api/paper-index-targets')", html)
        self.assertIn('宽基指数纸面目标', html)
        self.assertIn("self.path == '/api/paper-index-targets'", studio)
        self.assertIn('VP 只是成交额共振代理', studio)

    def test_home_renders_exposure_diagnostic_card(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="exposureAudit"', html)
        self.assertIn("api('/api/exposure-audit')", html)
        self.assertIn('A 线暴露拆解', html)
        self.assertIn("self.path == '/api/exposure-audit'", studio)

    def test_home_renders_strategy_records_and_benchmark(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('策略净值', html)
        self.assertIn('全策略净值总览', html)
        self.assertIn('同期 benchmark', html)
        self.assertIn('id="homeFocus"', html)
        self.assertIn('id="homeAll"', html)
        self.assertIn('id="homeStrategyCapital"', html)
        self.assertIn('id="homeStrategyScenario"', html)
        self.assertIn('strategySummaryToken', html)
        self.assertIn('data-home-strategy', html)
        self.assertIn('coveredExperiments', html)
        self.assertIn('id="routeStrategySummary"', html)
        self.assertIn('id="routeStrategyArchive"', html)
        self.assertIn('const renderHomeCurves', html)
        self.assertIn('相对 benchmark', html)
        self.assertIn('strategyRecords = records', html)
        self.assertIn('公告字段 / 权益措辞', html)
        self.assertIn('评估合同：', html)
        self.assertIn('Route B 性能准入', html)
        self.assertIn("/api/strategy-results/${capital}/${scenario}", html)
        self.assertIn('strategy-results-v1', (Path(__file__).with_name('STRATEGY_RESULTS.md')).read_text(encoding='utf8'))
        self.assertIn("/api/strategy-results/", studio)
        self.assertIn("self.path == '/api/performance-status'", studio)

    def test_latest_review_route_is_not_pinned_to_an_old_date(self):
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn("reviews = sorted(HERE.glob('REVIEW_*.md'))", studio)
        self.assertIn("'/review/latest': reviews[-1]", studio)

    def test_home_renders_local_paper_account(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="paperAccount"', html)
        self.assertIn("api('/api/paper-account')", html)
        self.assertIn("self.path == '/api/paper-account'", studio)
        self.assertIn('paper_account=server.paper_account', studio)

    def test_home_renders_route_status_cards(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="routeStatus"', html)
        self.assertIn('路线 A · ETF / 指数 / 风险预算', html)
        self.assertIn('路线 B · 股票 / 多因子 / Swan β', html)
        self.assertIn('route_a_etf_coverage', html)
        self.assertIn('FTShare ETF 覆盖', html)
        self.assertIn('catalog_status', html)
        self.assertIn('available_at', html)
        self.assertIn('payload 可用事实', html)
        self.assertIn('/api/route-b-source-audit', html)
        self.assertIn('/api/route-b-free-sources', html)
        self.assertIn('freeSources', html)
        self.assertIn('route_b_source_audit', studio)
        self.assertIn('routeAPerformance', html)

    def test_route_a_status_aggregates_only_read_only_artifacts(self):
        report = route_a_status()
        self.assertEqual(report['protocol'], 'route-a-readiness-v1')
        self.assertEqual(report['status'], report['readiness'])
        self.assertEqual(report['next_action'], report['forward']['next_action'])
        self.assertTrue(report['read_only'])
        self.assertFalse(report['broker_order_submitted'])
        self.assertFalse(report['future_returns_recorded'])
        self.assertEqual(report['forward']['recorded_count'], 0)
        self.assertEqual(report['paper']['target_groups'], 6)
        self.assertEqual(report['candidate']['ledger_entries'], 1)
        self.assertTrue(report['candidate']['ledger_consistent'])
        self.assertEqual(report['event_trigger']['status'], 'audit_only')
        self.assertEqual(report['event_trigger']['public_index_events']['status'], 'missing')
        self.assertFalse(report['event_trigger']['candidate_execution']['future_returns_recorded'])

    def test_route_a_status_endpoint_and_home_card_are_wired(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn("self.path == '/api/route-a-status'", studio)
        self.assertIn('state.route_a_status', html)
        self.assertIn('ledger_consistent', studio)
        self.assertIn('id="eventTrigger"', html)
        self.assertIn('事件触发与执行账本', html)

    def test_home_renders_route_b_schema_audit_summary(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        self.assertIn('candidate_fields', html)
        self.assertIn('schema.table_count', html)
        self.assertIn('schema.schema_sha256', html)

    def test_home_renders_route_b_gate_reasons(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('state.route_b_gate', html)
        self.assertIn('/api/route-b-gate', html)
        self.assertIn('route_b_gate=server.route_b_gate', studio)

    def test_home_exposes_read_only_health_summary(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('state.health || {}', html)
        self.assertIn("'/api/health'", studio)
        self.assertIn('health=server.health', studio)

    def test_home_exposes_snapshot_inventory(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('state.snapshots || []', html)
        self.assertIn('正式可用', html)
        self.assertIn("self.path == '/api/snapshots'", studio)
        self.assertIn('snapshots=server.snapshots', studio)

    def test_home_links_route_a_candidate_selection_report(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('href="/route-a-selection"', html)
        self.assertIn("'/route-a-selection': HERE/'ROUTE_A_SELECTION.md'", studio)

    def test_capital_adaptive_diagnostic_verifies_csv_and_curve_hashes(self):
        report = capital_adaptive_diagnostic()
        self.assertEqual(len(report['rows']), 144)
        self.assertEqual(len(report['curve_keys']), 144)
        curve = capital_adaptive_diagnostic('CN99:STRICT:R_10000_base')['curve']
        self.assertEqual(curve['days'][0], '20180131')
        self.assertEqual(len(curve['days']), len(curve['nav']))

    def test_home_renders_capital_adaptive_execution_diagnostic(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="capitalAdaptive"', html)
        self.assertIn("api('/api/capital-adaptive')", html)
        self.assertIn("self.path == '/api/capital-adaptive'", studio)
        self.assertIn('capital-adaptive/curve', studio)

    def test_research_playbook_is_wired_into_the_studio(self):
        root = Path(__file__).parent
        html = (root / 'studio.html').read_text(encoding='utf8')
        studio = (root / 'studio.py').read_text(encoding='utf8')
        playbook = (root / 'RESEARCH_PLAYBOOK.md').read_text(encoding='utf8')
        self.assertTrue((root / 'RESEARCH_PLAYBOOK.md').is_file())
        self.assertIn('href="/research-playbook"', html)
        self.assertIn('研究手册', html)
        self.assertIn("'/research-playbook': HERE/'RESEARCH_PLAYBOOK.md'", studio)
        self.assertIn("HERE/'RESEARCH_PLAYBOOK.md'", studio)
        self.assertIn('## 6. Dashboard 的阅读顺序', playbook)
        self.assertIn('## 7. 定期复盘节奏', playbook)

    def test_latest_review_is_wired_into_workbench_and_studio(self):
        root = Path(__file__).parent
        review = root / 'REVIEW_2026-12-25.md'
        historical_review = root / 'REVIEW_2026-12-26.md'
        html = (root / 'studio.html').read_text(encoding='utf8')
        studio = (root / 'studio.py').read_text(encoding='utf8')
        workbench = (root / 'WORKBENCH.md').read_text(encoding='utf8')
        self.assertTrue(review.is_file())
        self.assertTrue(historical_review.is_file())
        self.assertIn('最新校验附录', workbench)
        self.assertIn('阶段复盘', workbench)
        self.assertIn('href="/review/latest"', html)
        self.assertIn("reviews = sorted(HERE.glob('REVIEW_*.md'))", studio)
        self.assertIn("'/review/latest': reviews[-1]", studio)
        self.assertIn('Route A', review.read_text(encoding='utf8'))
        self.assertIn('Route B', review.read_text(encoding='utf8'))

    def test_program_control_plane_is_wired_and_valid(self):
        from . import program

        root = Path(__file__).parent
        html = (root / 'studio.html').read_text(encoding='utf8')
        studio = (root / 'studio.py').read_text(encoding='utf8')
        self.assertEqual(program.validate(program.load()), [])
        self.assertIn('id="programControl"', html)
        self.assertIn('state.program', html)
        self.assertIn('program=server.program', studio)
        self.assertIn("'/program': HERE/'PROGRAM.md'", studio)

    def test_organization_audit_is_wired_into_state_and_home(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('state.organization', html)
        self.assertIn('组织一致性', html)
        self.assertIn('晋级证据', html)
        self.assertIn("self.path == '/api/organization'", studio)
        self.assertIn('organization=server.organization', studio)

    def test_experiment_plan_is_wired_into_state_and_api(self):
        studio = Path('research/studio.py').read_text(encoding='utf8')
        html = Path('research/studio.html').read_text(encoding='utf8')
        self.assertIn("self.path == '/api/experiment-plan'", studio)
        self.assertIn('experiment_plan=server.experiment_plan', studio)
        self.assertIn('experimentPlan', html)

    def test_roadmap_is_wired_as_read_only_index(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('研究路线图', html)
        self.assertIn("self.path == '/api/roadmap'", studio)
        self.assertIn('roadmap=server.roadmap', studio)
        self.assertIn("'/roadmap': HERE/'ROADMAP.md'", studio)

    def test_control_plane_fingerprint_changes_when_registry_file_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in studio_module.CONTROL_PLANE_FILES:
                (root / name).write_text(name, encoding='utf8')
            first = studio_module.control_plane_fingerprint(root)
            (root / 'roadmap.json').write_text('changed', encoding='utf8')
            second = studio_module.control_plane_fingerprint(root)
        self.assertNotEqual(first, second)

    def test_home_contains_control_plane_staleness_banner(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio_source = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="freshness"', html)
        self.assertIn('_state_response(self.server)', studio_source)
        self.assertIn("控制面已变化，请重启工作台后再运行实验。", studio_source)

    def test_studio_supports_isolated_loopback_port(self):
        studio_source = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn("parser.add_argument('--port', type=int, default=8876)", studio_source)
        self.assertIn("ALLOWED_HOSTS.update(hosts)", studio_source)

    def test_home_renders_cn76_holdout_diagnostic(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="holdoutAudit"', html)
        self.assertIn("api('/api/cn76-holdout')", html)
        self.assertIn("self.path == '/api/cn76-holdout'", studio)

    def test_candidate_diagnostic_verifies_archive_hash_and_is_not_formal(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            csv = root / 'candidate.csv'
            csv.write_text(
                'candidate,capital,scenario,cagr,max_drawdown,average_candidate,average_cash,fees,trades\n'
                '511010.SH,10000,base,0.01,-0.2,0,0.5,1,2\n', encoding='utf8')
            report = root / 'candidate.json'
            report.write_text(json.dumps({'csv_sha256': hashlib.sha256(csv.read_bytes()).hexdigest()}), encoding='utf8')
            result = candidate_etf_diagnostic(report, csv)
            self.assertTrue(result['read_only'])
            self.assertFalse(result['formal_strategy'])
            self.assertEqual(result['rows'][0]['candidate'], '511010.SH')

    def test_home_renders_candidate_diagnostic_card_and_api(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="candidateEtf"', html)
        self.assertIn("api('/api/etf-candidate')", html)
        self.assertIn("self.path == '/api/etf-candidate'", studio)

    def test_home_renders_candidate_execution_audit(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="candidateExecution"', html)
        self.assertIn("api('/api/candidate-execution')", html)
        self.assertIn('候选执行审计', html)
        self.assertIn("self.path == '/api/candidate-execution'", studio)

    def test_factor_contract_window_mapping_is_renderable(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        self.assertIn('Array.isArray(data.evaluation_contract?.windows)', html)
        self.assertIn('Object.keys(data.evaluation_contract?.windows || {})', html)

    def test_forward_status_is_read_only_and_home_visible(self):
        entry = {
            'days': ['20261231', '20270104', '20270105'],
            'sealed': '2026-12-31T16:01:00+08:00',
            'sha256': 'a' * 64,
        }
        with mock.patch.object(forward_status.forward, 'MONTHS', ('202612', '202701')), \
                mock.patch.object(forward_status.forward, 'read_journal', return_value={'202612': entry}):
            report = forward_status.status_payload(datetime(2027, 1, 10, 12, 0, tzinfo=forward_status.forward.ZONE))
        self.assertEqual(report['recorded_count'], 1)
        self.assertEqual(report['missing'], [])
        self.assertTrue(report['read_only'])
        self.assertFalse(report['broker_order_submitted'])
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="forwardStatus"', html)
        self.assertIn("api('/api/forward-status')", html)
        self.assertIn('CN83-FWD1', html)
        self.assertIn("api('/api/route-a-status')", html)
        self.assertIn("self.path == '/api/forward-status'", studio)

    def test_forward_status_waits_for_month_end_window(self):
        with mock.patch.object(forward_status.forward, 'MONTHS', ('202612',)), \
                mock.patch.object(forward_status.forward, 'read_journal', return_value={}):
            report = forward_status.status_payload(datetime(2026, 12, 24, 12, 0,
                                                            tzinfo=forward_status.forward.ZONE))
        self.assertEqual(report['next_action'], 'wait')
        self.assertEqual(report['estimated_window'], '2026-12-31 16:00 Asia/Shanghai')

    def test_forward_preflight_api_is_wired(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn("self.path == '/api/forward-preflight'", studio)
        self.assertIn("api('/api/forward-preflight')", html)
        self.assertIn("self.path == '/api/forward-cn83-preflight'", studio)
