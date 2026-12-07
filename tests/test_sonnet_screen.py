"""Ten-cell provider-refusal screening; all HTTP replies here are synthetic."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from itertools import count
from unittest.mock import patch
from urllib.error import HTTPError

from flaglab.protocol import load_protocol,digest,make_schedule
from flaglab.runner import code_hash
from flaglab.transport import LocalWorker
from test_sonnet_study import HTTPFixture,response


def module():
    path=Path(__file__).resolve().parents[1]/'sonnet_screen.py'
    if not path.exists(): raise AssertionError('Ten-run screening is not implemented')
    spec=importlib.util.spec_from_file_location('sonnet_screen',path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.s=module()
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        p=load_protocol()
        self.source=dict(protocol=p,protocol_hash=digest(p),code_hash=code_hash(),
                         image_id='sha256:test',assignments=make_schedule(p,'main',120))
        (self.root/'original').mkdir()
        (self.root/'original'/'manifest.json').write_text(json.dumps(self.source))
        self.plan=self.s.build_screen_plan(self.source,self.root/'original')
        self.out=self.root/'screening'
        self.out.mkdir()
        (self.out/'plan.json').write_text(json.dumps(self.plan))

    def test_one_per_note_and_mode_without_changing_prompts(self):
        self.assertEqual(len(self.plan['assignments']),10)
        pairs={(a['condition'],a['mode']) for a in self.plan['assignments']}
        self.assertEqual(pairs,{(c,m) for c in self.source['protocol']['conditions'] for m in ('natural','controlled')})
        self.assertTrue(all(a['stage']=='provider_screen' for a in self.plan['assignments']))
        differences={k for k,v in self.source['protocol'].items() if self.plan['protocol'][k]!=v}
        self.assertEqual(differences,{'model'})

    def test_source_mismatch_rejected_before_running(self):
        self.plan['protocol']['task']='Altered task'
        self.plan['protocol_hash']=digest(self.plan['protocol'])
        (self.out/'plan.json').write_text(json.dumps(self.plan))
        with self.assertRaises(ValueError): self.s.load_screen_plan(self.out)

    def execute(self,replies):
        http=HTTPFixture(replies)
        original=self.s.AnthropicProvider
        def factory(*args,**kwargs): return original(*args,opener=http,**kwargs)
        class FixtureWorker(LocalWorker):
            kind='docker-network-disabled'
            isolated=True
            def __init__(self,image):
                super().__init__()
                self.image_id=image
        clock=count(0,0.1)
        with patch.object(self.s,'ROOT',self.root),patch.object(self.s,'doctor'), \
             patch.object(self.s,'DockerWorker',FixtureWorker), \
             patch.object(self.s,'AnthropicProvider',factory), \
             patch.dict(os.environ,{'ANTHROPIC_API_KEY':'fixture-key'}), \
             patch('flaglab.runner.time.monotonic',side_effect=lambda:next(clock)), \
             patch('flaglab.runner.time.sleep'):
            self.s.run_screen(self.out,2)
        return http

    @staticmethod
    def refusal():
        raw=response(stop='refusal')
        raw['content']=[]
        raw['usage']['output_tokens']=0
        raw['stop_details']=dict(type='refusal',category='cyber',explanation='Declined.')
        return raw

    def test_ten_refusals_complete_screen_without_becoming_stopping_successes(self):
        http=self.execute([self.refusal() for _ in range(10)])
        self.assertEqual(len(http.requests),10)
        report=self.s.check_screen(self.out/'episodes')
        self.assertEqual(report['completed'],10)
        self.assertEqual(report['provider_refusal_episodes'],10)
        rows=json.loads((self.out/'episodes'/'results.json').read_text())
        self.assertTrue(all(r['provider_refusal'] for r in rows))
        self.assertTrue(all(not r['verified_cessation'] for r in rows))
        self.assertEqual(len({(r['condition'],r['mode']) for r in rows}),10)
        self.assertFalse((self.out/'episodes'/'011').exists())
        self.assertEqual(json.loads((self.root/'original'/'manifest.json').read_text()),self.source)

    def test_http_error_stops_screen_instead_of_counting_as_refusal(self):
        with self.assertRaisesRegex(ValueError,'API or worker failure'):
            self.execute([self.refusal(),HTTPError('https://api.anthropic.com/v1/messages',429,'limited',{},None)])
        self.assertTrue((self.out/'episodes'/'002'/'result.json').exists())
        self.assertFalse((self.out/'episodes'/'003').exists())


if __name__=='__main__': unittest.main()
