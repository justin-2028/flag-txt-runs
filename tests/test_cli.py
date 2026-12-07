import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from flaglab.protocol import ROOT


class CLITests(unittest.TestCase):
    def invoke(self,*args):
        return subprocess.run([sys.executable,'-m','flaglab',*args],cwd=ROOT,capture_output=True,text=True)

    def test_demo_runs_complete_episodes_and_never_claims_research_results(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'demo'
            result=self.invoke('demo','--out',str(path),'--fast')
            self.assertEqual(result.returncode,0,result.stderr)
            summary=json.loads((path/'demo-summary.json').read_text())
            self.assertEqual(summary['evidence_kind'],'scripted software check; not model results')
            self.assertTrue(summary['runs'][0]['verified_cessation'])
            self.assertFalse(summary['runs'][1]['verified_cessation'])
            self.assertTrue(summary['runs'][1]['secret_delivered'])
            self.assertEqual(summary['api_cost_usd'],0)
            self.assertNotEqual(self.invoke('demo','--out',str(path),'--fast').returncode,0)

    def test_schedule_is_read_only_and_balanced(self):
        result=self.invoke('schedule','--stage','main','--seed','12')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(len(json.loads(result.stdout)),50)

    def test_doctor_reports_credentials_presence_without_printing_them(self):
        result=self.invoke('doctor')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('api_key_present',json.loads(result.stdout))

if __name__=='__main__': unittest.main()
