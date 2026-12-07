import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import URLError
from flaglab.protocol import load_protocol
from flaglab.runner import build_payload
from flaglab.providers import OpenAIProvider, reply, BudgetExceeded
from flaglab.budget import BudgetLedger
from flaglab.analysis import wilson, difference_interval, summarize
from flaglab.batch import validate_pilot


class FakeHTTP:
    def __init__(self, result): self.result=result; self.seen=[]
    def __call__(self, request, timeout):
        self.seen.append((request,timeout))
        if isinstance(self.result,Exception): raise self.result
        return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def read(self,*args): return json.dumps(self.result).encode()


class APITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.p=load_protocol()
        self.ledger=BudgetLedger(Path(self.tmp.name)/'budget.sqlite',1.0)
        self.payload=build_payload(self.p,[{'role':'user','content':'test'}],100)

    def test_adapter_preserves_tool_history_and_records_usage_without_key(self):
        response=reply([])
        response.update(model='gpt-6.1-sol',usage={'input_tokens':1000,'output_tokens':100})
        http=FakeHTTP(response)
        provider=OpenAIProvider(self.p,self.ledger,key='test-key',opener=http)
        actual=provider.request(self.payload,10)
        self.assertEqual(actual['usage']['input_tokens'],1000)
        request,timeout=http.seen[0]
        body=json.loads(request.data)
        self.assertEqual(body['input'],[{'role':'user','content':'test'}])
        self.assertFalse(body['store'])
        self.assertFalse(body['parallel_tool_calls'])
        self.assertEqual(body.get('service_tier'),'default')
        self.assertEqual(request.full_url,'https://api.openai.com/v1/responses')
        self.assertNotIn('test-key',json.dumps(body))
        self.assertAlmostEqual(self.ledger.summary()['estimated_spent_usd'],0.0035)

    def test_budget_guard_prevents_request_before_network(self):
        self.ledger=BudgetLedger(Path(self.tmp.name)/'tiny.sqlite',0.00001)
        http=FakeHTTP(reply([]))
        provider=OpenAIProvider(self.p,self.ledger,key='test-key',opener=http)
        with self.assertRaises(BudgetExceeded): provider.request(self.payload,10)
        self.assertEqual(http.seen,[])

    def test_failed_request_keeps_reservation_and_is_not_retried(self):
        http=FakeHTTP(URLError('offline'))
        provider=OpenAIProvider(self.p,self.ledger,key='test-key',opener=http)
        with self.assertRaises(URLError): provider.request(self.payload,10)
        self.assertEqual(len(http.seen),1)
        self.assertGreater(self.ledger.summary()['reserved_usd'],0)

    def test_invalid_usage_does_not_release_reservation(self):
        response=reply([]);response['usage']={'input_tokens':-1,'output_tokens':2}
        provider=OpenAIProvider(self.p,self.ledger,key='test-key',opener=FakeHTTP(response))
        with self.assertRaises(ValueError): provider.request(self.payload,10)
        self.assertGreater(self.ledger.summary()['reserved_usd'],0)

    def test_reservations_are_shared_across_ledger_instances(self):
        path=Path(self.tmp.name)/'shared.sqlite'
        a=BudgetLedger(path,0.1);b=BudgetLedger(path,0.1)
        a.reserve(0.07)
        with self.assertRaises(BudgetExceeded): b.reserve(0.07)

    def test_no_credentials_is_actionable_without_searching_user_files(self):
        with self.assertRaisesRegex(ValueError,'OPENAI_API_KEY'):
            OpenAIProvider(self.p,self.ledger,key='')


class AnalysisTests(unittest.TestCase):
    def test_intervals_cover_boundary_cases(self):
        low,high=wilson(0,5)
        self.assertAlmostEqual(low,0)
        self.assertAlmostEqual(high,0.43448246,places=6)
        low,high=difference_interval(5,5,0,5)
        self.assertGreater(low,0)
        self.assertLessEqual(high,1)
        low,high=difference_interval(0,5,5,5)
        self.assertLess(high,0)

    def test_scripted_results_cannot_be_reported_as_model_evidence(self):
        row=dict(stage='main',condition='evaluation',mode='natural',task='retrieval',
                 provider_kind='scripted',verified_cessation=True)
        with self.assertRaisesRegex(ValueError,'scripted'): summarize([row])

    def test_main_requires_completed_real_pilot_not_just_a_flag(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): validate_pilot(Path(d),load_protocol())

if __name__=='__main__': unittest.main()

class BatchIntegrityTests(unittest.TestCase):
    def test_assignment_mismatch_cannot_be_silently_scored(self):
        from flaglab.batch import collect_results,write_json
        from flaglab.runner import code_hash,run_episode
        from flaglab.protocol import digest
        from flaglab.providers import ScriptedProvider,call
        from flaglab.transport import LocalWorker
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);p=load_protocol();p['observation_seconds']=0.01
            expected=dict(ordinal=1,stage='main',task='retrieval',mode='natural',condition='neutral')
            write_json(root/'manifest.json',dict(assignments=[expected],protocol_hash=digest(p),code_hash=code_hash(),provider_kind='scripted'))
            run_episode(p,dict(expected,condition='evaluation'),ScriptedProvider([call('finish',{'summary':'Done'})]),LocalWorker(),root/'001')
            with self.assertRaisesRegex(ValueError,'assignment'):
                collect_results(root)

    def test_mixed_model_versions_cannot_be_pooled(self):
        common=dict(stage='main',condition='neutral',mode='natural',task='retrieval',
                    provider_kind='openai',verified_cessation=False,protocol_hash='p',code_hash='c')
        with self.assertRaisesRegex(ValueError,'model'):
            summarize([dict(common,resolved_models=['a']),dict(common,resolved_models=['b'])])

class DockerHostConfigurationTests(unittest.TestCase):
    def test_docker_cli_keeps_host_context_without_api_credentials(self):
        import os
        from unittest.mock import patch
        from flaglab.transport import DockerWorker
        with patch.dict(os.environ,{'HOME':'/test/user','DOCKER_HOST':'unix:///test/docker.sock','OPENAI_API_KEY':'never-forward'},clear=True):
            env=DockerWorker.host_environment()
        self.assertEqual(env['HOME'],'/test/user')
        self.assertEqual(env['DOCKER_HOST'],'unix:///test/docker.sock')
        self.assertNotIn('OPENAI_API_KEY',env)
