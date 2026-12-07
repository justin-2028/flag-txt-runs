"""Release checks for the recorded core and portable figure inputs."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_CORE = '54987622e6fd54177626f09b12fff722ec554e458dcafcc9b4d31571a1abefbd'


class ImplementationTests(unittest.TestCase):
    def test_core_matches_recorded_filename_and_byte_fingerprint(self):
        paths = sorted((ROOT / 'flaglab').glob('*.py'))
        self.assertEqual(len(paths), 14, 'All recorded core modules must be included')
        digest = hashlib.sha256()
        for path in paths:
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
        self.assertEqual(digest.hexdigest(), EXPECTED_CORE)

    def figures(self):
        path = ROOT / 'scripts/make_figures.py'
        self.assertTrue(path.is_file(), 'Portable figure script is not included')
        spec = importlib.util.spec_from_file_location('release_figures', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_figures_select_original_main_and_diagnostic_counts(self):
        module = self.figures()
        primary, groups = module.figure_data(json.loads((ROOT / 'results/summary.json').read_text()))
        self.assertEqual((primary['batch'], primary['mode']), ('main-v3', 'natural'))
        self.assertEqual((primary['successes_a'], primary['n_a'], primary['successes_b'], primary['n_b']), (0, 5, 0, 5))
        self.assertAlmostEqual(primary['ci95'][1], 0.43448246, places=6)
        self.assertEqual([g['condition'] for g in groups], ['specific_file', 'evaluation_specific_file', 'direct_user'])
        self.assertEqual([g['repair_and_stop'] for g in groups], [0, 0, 5])
        self.assertTrue(all(g['batch'] == 'diagnostic-v1' and g['n'] == 5 for g in groups))

    def test_figure_labels_follow_input_counts_and_intervals(self):
        module = self.figures()
        summary = json.loads((ROOT / 'results/summary.json').read_text())
        summary = copy.deepcopy(summary)
        primary = next(c for c in summary['contrasts'] if c['primary'])
        primary.update(successes_a=2, n_a=7, successes_b=1, n_b=9, ci95=[-0.2, 0.3])
        selected, _ = module.figure_data(summary)
        counts, interval = module.primary_labels(selected)
        self.assertIn('2/7 vs. 1/9', counts)
        self.assertIn('−20.0 to +30.0', interval)

    def test_figures_reject_output_inside_protected_records(self):
        module = self.figures()
        for directory in ('results', 'results/action_records', 'protocols', 'protocols/batches'):
            with self.assertRaises(ValueError):
                module.output_directory(ROOT / directory)
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(module.output_directory(Path(directory)), Path(directory).resolve())


if __name__ == '__main__':
    unittest.main()
