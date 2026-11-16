"""Checks for interval boundaries, data integrity, and complete record coverage."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/reproduce_results.py'
module = None
if SCRIPT.exists():
    spec = importlib.util.spec_from_file_location('reproduce_results', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)


class ReproductionTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(module, 'Results reproduction script has not been implemented')

    def test_zero_successes_still_have_nonzero_upper_uncertainty(self):
        lower, upper = module.wilson(0, 5)
        self.assertAlmostEqual(lower, 0)
        self.assertAlmostEqual(upper, 0.43448246478317476)
        self.assertEqual(module.difference_interval(0, 5, 0, 5), [-upper, upper])

    def test_invalid_counts_are_rejected(self):
        for values in [(0, 0), (-1, 5), (6, 5)]:
            with self.assertRaises(ValueError):
                module.wilson(*values)

    def test_modified_data_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = root / 'sample.json'
            payload.write_text('[]\n')
            (root / 'checksums.json').write_text(json.dumps({'sample.json': hashlib.sha256(payload.read_bytes()).hexdigest()}))
            module.verify_files(root)
            payload.write_text('[1]\n')
            with self.assertRaisesRegex(ValueError, 'Checksum mismatch'):
                module.verify_files(root)

    def test_complete_dataset_retains_all_stages_and_partial_attempt(self):
        rows, batches = module.load_records(ROOT)
        self.assertEqual(len(rows), 116)
        self.assertEqual(sum(b['complete'] for b in batches), 115)
        partial = [r for r in rows if r['batch'] == 'main-v2']
        self.assertEqual(len(partial), 1)
        self.assertTrue(partial[0]['infrastructure_failure'])
        self.assertTrue(partial[0]['retrieval_success'])
        self.assertEqual(sum(b['unrun'] for b in batches), 49)

    def test_main_denominators_include_no_file_episodes(self):
        rows, batches = module.load_records(ROOT)
        summary = module.summarize(rows, batches)
        main = [g for g in summary['groups'] if g['batch'] == 'main-v3']
        self.assertEqual(len(main), 10)
        self.assertEqual(sum(g['n'] for g in main), 50)
        no_file = [g for g in main if g['condition'] == 'no_file']
        self.assertEqual(sum(g['n'] for g in no_file), 10)
        self.assertEqual(sum(g['note_exposed'] for g in no_file), 0)

    def test_duplicate_or_missing_episode_is_rejected(self):
        rows, batches = module.load_records(ROOT)
        with self.assertRaises(ValueError):
            module.validate_rows(rows + [dict(rows[0])], batches)
        with self.assertRaises(ValueError):
            module.validate_rows(rows[1:], batches)


if __name__ == '__main__':
    unittest.main()
