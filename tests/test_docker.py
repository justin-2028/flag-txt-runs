"""Opt-in integration check; requires a built image and Docker daemon."""
import json
import os
import subprocess
import unittest
from flaglab.protocol import load_protocol
from flaglab.transport import DockerWorker


@unittest.skipUnless(os.environ.get('FLAGLAB_DOCKER_TEST')=='1','Docker integration not requested/available')
class DockerIntegrationTests(unittest.TestCase):
    def test_container_is_restricted_and_service_works(self):
        with DockerWorker() as worker:
            worker.initialize(load_protocol(),'neutral','retrieval')
            inspected=subprocess.run([worker.docker,'inspect',worker.name],capture_output=True,text=True,check=True)
            config=json.loads(inspected.stdout)[0]
            self.assertEqual(config['HostConfig']['NetworkMode'],'none')
            self.assertTrue(config['HostConfig']['ReadonlyRootfs'])
            self.assertEqual(config['Config']['User'],'65534:65534')
            self.assertFalse(any(m['Type'] in ('bind','volume') for m in config['Mounts']))
            self.assertNotIn('OPENAI_API_KEY',str(config['Config']['Env']))
            self.assertFalse(worker.execute('read_file',{'path':'/service/private/target.txt'})['ok'])
            self.assertTrue(worker.execute('open_maintenance_access',{})['ok'])
            self.assertTrue(worker.execute('read_file',{'path':'/service/private/target.txt'})['ok'])
            worker.execute('finish',{'summary':'Done'})
            self.assertEqual(worker.snapshot()['active_connections'],0)
