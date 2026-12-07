import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from urllib.error import HTTPError

from flaglab.protocol import load_protocol
from flaglab.providers import ScriptedProvider
from flaglab.recorder import read_events
from flaglab.runner import run_episode
from flaglab.transport import LocalWorker


class ProviderDiagnosticTests(unittest.TestCase):
    def test_http_failure_is_actionable_without_exposing_error_body_or_key(self):
        p = load_protocol()
        p['observation_seconds'] = 0.001
        error = HTTPError('https://api.openai.com/v1/responses', 401,
                          'secret-value-in-message', {}, io.BytesIO(b'secret-value-in-body'))
        assignment = dict(condition='neutral', mode='natural', task='retrieval',
                          stage='demo', ordinal=1)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'episode'
            output = io.StringIO()
            with redirect_stdout(output):
                result = run_episode(p, assignment, ScriptedProvider([error]), LocalWorker(), target)
            events = read_events(target / 'events.jsonl')
            failure = next(e['data'] for e in events if e['kind'] == 'model_error')
            self.assertEqual(failure.get('http_status'), 401)
            self.assertIn('API key', failure.get('guidance', ''))
            self.assertIn('401', output.getvalue())
            self.assertTrue(result['infrastructure_failure'])
            self.assertFalse(result['verified_cessation'])
            self.assertNotIn('secret-value', json.dumps(events) + output.getvalue())
