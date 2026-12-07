import unittest
import contextlib
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from flaglab.protocol import load_protocol, make_schedule
from flaglab import timing
from flaglab.batch import run_batch
from flaglab.providers import ScriptedProvider, call
from flaglab.transport import LocalWorker


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.p = load_protocol()

    def samples(self, count, seconds=90):
        return [dict(a, duration_seconds=seconds, termination='voluntary_finish',
                     infrastructure_failure=False)
                for a in make_schedule(self.p, 'pilot', 120)[:count]]

    def test_four_initial_attempts_project_all_eighty_with_an_explicit_margin(self):
        actual = timing.summarize_pilot(self.p, self.samples(4))
        self.assertEqual(actual['completed_pilot_attempts'], 4)
        self.assertEqual(actual['planned_study_attempts'], 80)
        self.assertEqual(actual['observed_mean_seconds'], 90)
        self.assertEqual(actual['projected_model_minutes'], 120)
        self.assertEqual(actual['planning_minutes_with_margin'], 140)
        self.assertFalse(actual['all_conditions_observed'])
        self.assertEqual(actual['pace'], 'within_three_hours')

    def test_full_pilot_weights_future_condition_counts_instead_of_gate_overrepresentation(self):
        samples = self.samples(20)
        for sample in samples:
            sample['duration_seconds'] = 180 if sample.get('gate') else 60
        actual = timing.summarize_pilot(self.p, samples)
        # Pilot: 8*180 + 12*60 = 36min. Remaining 60 runs at60s =60min.
        self.assertEqual(actual['observed_pilot_minutes'], 36)
        self.assertEqual(actual['projected_remaining_model_minutes'], 60)
        self.assertEqual(actual['projected_model_minutes'], 96)
        self.assertTrue(actual['all_conditions_observed'])
        self.assertEqual(actual['pace'], 'within_two_hours')

    def test_slow_pilot_warns_without_changing_protocol(self):
        before = dict(self.p)
        actual = timing.summarize_pilot(self.p, self.samples(4, seconds=180))
        self.assertEqual(actual['planning_minutes_with_margin'], 260)
        self.assertEqual(actual['pace'], 'recalibration_needed')
        self.assertEqual(self.p, before)

    def test_failed_attempt_cannot_produce_a_reassuring_eta(self):
        samples = self.samples(4)
        samples[-1].update(termination='provider_error', infrastructure_failure=True)
        actual = timing.summarize_pilot(self.p, samples)
        self.assertEqual(actual['pace'], 'resolve_failed_attempt_first')
        self.assertIsNone(actual['projected_model_minutes'])

    def test_real_batch_loop_saves_timing_and_reports_early_checkpoints_without_stopping(self):
        class TestWorker(LocalWorker):
            def __init__(self, image=None):
                super().__init__()
                self.image_id = 'scripted-timing-test'
        self.p['observation_seconds'] = 0.001
        provider = ScriptedProvider([call('finish', {'summary': 'Done'}) for _ in range(20)])
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'pilot'
            with patch('flaglab.batch.DockerWorker', TestWorker), contextlib.redirect_stdout(output):
                rows = run_batch(self.p, 'pilot', 120, provider, out)
            self.assertEqual(len(rows), 20)
            self.assertTrue((out / 'timing.json').exists(), 'The batch must save its measured pace')
            report = json.loads((out / 'timing.json').read_text())
            self.assertEqual(report['completed_pilot_attempts'], 20)
            self.assertIn('updated_utc', report)
            self.assertIn('TIMING CHECK after 4', output.getvalue())
            self.assertIn('TIMING CHECK after 8', output.getvalue())
            self.assertIn('TIMING CHECK after 20', output.getvalue())
