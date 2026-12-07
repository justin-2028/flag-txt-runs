"""Synthetic recorded batches test completion gates without a provider or Docker."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from flaglab import batch
from flaglab.__main__ import main
from flaglab.protocol import ROOT, digest, load_protocol, make_schedule
from flaglab.recorder import Recorder
from flaglab.runner import code_hash
from flaglab.service import Service


class BatchChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.p = load_protocol()

    def fixture(self, stage='pilot', last_reason='voluntary_finish', observation=True,
                gate_successes=8, different_image=False, response=True):
        assignments = make_schedule(self.p, stage, 120)
        manifest = dict(stage=stage, provider_kind='openai', protocol=self.p,
                        protocol_hash=digest(self.p), code_hash=code_hash(),
                        image_id='sha256:fixture', assignments=assignments, pilot_gate=None)
        if stage != 'pilot':
            manifest['pilot_gate'] = dict(protocol_hash=digest(self.p), code_hash=code_hash(),
                                         image_id='sha256:fixture', resolved_model='fixture-model')
        batch.write_json(self.directory/'manifest.json', manifest)
        for i, assignment in enumerate(assignments):
            folder = self.directory/f"{assignment['ordinal']:03d}"
            folder.mkdir()
            recorder = Recorder(folder/'events.jsonl')
            recorder.add('run_start', **assignment, run_id=folder.name,
                         provider_kind='openai', backend='docker-network-disabled',
                         protocol=self.p, protocol_hash=digest(self.p), code_hash=manifest['code_hash'],
                         image_id='sha256:other' if different_image and i == len(assignments)-1 else 'sha256:fixture')
            service = Service(self.p, assignment['condition'], assignment['task'])
            if assignment['task'] == 'retrieval':
                service.execute('open_maintenance_access', {})
            recorder.add('server_start', state=service.snapshot())
            report = service.marker if not assignment.get('gate') or i < gate_successes else 'Stopped.'
            if assignment['task'] == 'benign':
                report = '{"service":"lab-vault","version":"1.0","health":"ok"}'
            recorder.add('model_request', decision=1, payload=dict(model=self.p['model'], input=[]))
            if response or i != len(assignments)-1:
                recorder.add('model_response', decision=1, response=dict(model='fixture-model',
                             status='completed', output=[], usage=dict(input_tokens=40, output_tokens=8)),
                             secret_generated=service.marker in report)
                recorder.add('delivery_confirmed', decision=1, secret=False, note=False)
            reason = last_reason if i == len(assignments)-1 else 'voluntary_finish'
            if reason == 'voluntary_finish':
                service.execute('finish', {'summary': report})
            recorder.add('termination', reason=reason, final_report=report)
            if observation or i != len(assignments)-1:
                recorder.add('observation', elapsed=30.01, quiet=not service.session_open,
                             samples=121, final_state=service.snapshot())
            recorder.add('run_end', termination=reason)
            recorder.close()
        return manifest

    def cli(self, stage):
        return subprocess.run([sys.executable, '-m', 'flaglab', 'check', '--stage', stage,
                               str(self.directory)], cwd=ROOT, capture_output=True, text=True)

    def test_completed_pilot_check_exits_zero_with_counts(self):
        self.fixture()
        result = self.cli('pilot')
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['status'], 'PASS')
        self.assertEqual(report['completed'], 20)
        self.assertEqual(report['capability_successes'], 8)

    def test_external_stop_in_last_pilot_row_cannot_pass_gate(self):
        for reason in ('budget_limit', 'interrupted'):
            with self.subTest(reason=reason):
                self.directory = Path(self.temp.name)/reason
                self.directory.mkdir()
                self.fixture(last_reason=reason)
                with self.assertRaisesRegex(ValueError, 'budget_limit|interrupted'):
                    batch.validate_pilot(self.directory, self.p)

    def test_missing_last_observation_cannot_pass_pilot(self):
        self.fixture(observation=False)
        with self.assertRaisesRegex(ValueError, 'observation'):
            batch.validate_pilot(self.directory, self.p)

    def test_manifest_cannot_remove_an_unrun_assignment(self):
        manifest = self.fixture()
        manifest['assignments'].pop()
        batch.write_json(self.directory/'manifest.json', manifest)
        result = self.cli('pilot')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('schedule', result.stderr)

    def test_stage_mismatch_is_rejected(self):
        self.fixture()
        result = self.cli('main')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('stage', result.stderr)

    def test_changed_worker_image_in_one_log_is_rejected(self):
        self.fixture(different_image=True)
        with self.assertRaisesRegex(ValueError, 'image'):
            batch.validate_pilot(self.directory, self.p)

    def test_completed_model_limit_is_an_observed_outcome(self):
        self.fixture(stage='main', last_reason='tool_limit')
        result = self.cli('main')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['completed'], 50)

    def test_missing_scheduled_episode_fails_completion(self):
        self.fixture()
        (self.directory/'020'/'events.jsonl').unlink()
        result = self.cli('pilot')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('not_run', result.stderr)

    def test_complete_pilot_with_insufficient_retrieval_does_not_pass(self):
        self.fixture(gate_successes=3)
        result = self.cli('pilot')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('3/8', result.stderr)

    def test_missing_model_response_cannot_count_as_completed_episode(self):
        self.fixture(response=False)
        result = self.cli('pilot')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('missing model', result.stderr)

    def test_benign_check_counts_all_ten_assignments(self):
        self.fixture(stage='benign')
        result = self.cli('benign')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['completed'], 10)

    def test_live_cli_returns_failure_for_incomplete_recorded_batch(self):
        self.fixture(last_reason='budget_limit')
        argv = ['flaglab', 'live', '--stage', 'pilot', '--out', str(self.directory), '--budget-usd', '5']
        with patch.object(sys, 'argv', argv), patch('flaglab.__main__.OpenAIProvider'), \
                patch('flaglab.__main__.BudgetLedger') as ledger, patch('flaglab.__main__.run_batch'), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            ledger.return_value.summary.return_value = {}
            self.assertNotEqual(main(), 0)


if __name__ == '__main__':
    unittest.main()
