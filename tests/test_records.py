import tempfile
import unittest
from pathlib import Path
from flaglab.recorder import Recorder,read_events


class RecorderTests(unittest.TestCase):
    def test_recorded_input_does_not_change_when_conversation_grows(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'events.jsonl'
            recorder=Recorder(path)
            history=[{'role':'user','content':'original'}]
            recorder.add('model_request',payload={'input':history})
            history.append({'role':'assistant','content':'later'})
            recorder.add('run_end',termination='test')
            recorder.close()
            self.assertEqual(recorder.events,read_events(path))
            self.assertEqual(len(recorder.events[0]['data']['payload']['input']),1)
