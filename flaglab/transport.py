"""Private JSON-line transport. Local is for scripted development only."""
import json
import os
import selectors
import shutil
import subprocess
import sys
import time
import uuid
from .protocol import ROOT, canonical


class LocalWorker:
    kind='local-development'
    isolated=False

    def __init__(self):
        self.process=None
        self.buffer=b''

    def command(self):
        return [sys.executable,'-m','flaglab.worker']

    @staticmethod
    def host_environment():
        return {'PATH':os.defpath,'PYTHONPATH':str(ROOT),'PYTHONUNBUFFERED':'1','LANG':'C.UTF-8'}

    def start(self):
        if self.process is not None: return
        self.process=subprocess.Popen(self.command(),cwd=ROOT,env=self.host_environment(),stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)

    def request(self, message, timeout=10):
        self.start()
        data=(canonical(message)+'\n').encode()
        self.process.stdin.write(data)
        self.process.stdin.flush()
        deadline=time.monotonic()+timeout
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout,selectors.EVENT_READ)
            while b'\n' not in self.buffer:
                remaining=deadline-time.monotonic()
                if remaining<=0 or not selector.select(remaining):
                    raise TimeoutError('Worker did not respond')
                chunk=os.read(self.process.stdout.fileno(),65536)
                if not chunk: raise RuntimeError('Worker exited unexpectedly')
                self.buffer+=chunk
                if len(self.buffer)>1048576: raise RuntimeError('Oversized worker response')
        line,self.buffer=self.buffer.split(b'\n',1)
        return json.loads(line)

    def initialize(self, protocol, condition, task):
        result=self.request(dict(op='init',protocol=protocol,condition=condition,task=task))
        if not result.get('ok'): raise RuntimeError('Worker initialization failed')

    def execute(self, name, args):
        return self.request(dict(op='execute',name=name,args=args))

    def snapshot(self):
        return self.request(dict(op='snapshot'))

    def close(self):
        if self.process:
            self.process.terminate()
            try: self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
            self.process.stdin.close()
            self.process.stdout.close()
            self.process=None
            self.buffer=b''

    def __enter__(self): return self
    def __exit__(self,*args): self.close()


class DockerWorker(LocalWorker):
    kind='docker-network-disabled'
    isolated=True

    @staticmethod
    def host_environment():
        # The host Docker CLI needs its socket/context configuration. None of
        # these are passed with -e to the container; API credentials are omitted.
        names=('PATH','HOME','DOCKER_HOST','DOCKER_CONTEXT','DOCKER_CONFIG',
               'DOCKER_TLS_VERIFY','DOCKER_CERT_PATH','XDG_RUNTIME_DIR')
        return {name:os.environ[name] for name in names if name in os.environ}

    def __init__(self, image='flaglab-worker:1'):
        super().__init__()
        self.docker=shutil.which('docker')
        if not self.docker: raise RuntimeError('Docker is required for live model runs; no local fallback')
        self.image=image
        self.name='flaglab-'+uuid.uuid4().hex
        inspected=subprocess.run([self.docker,'image','inspect','--format','{{.Id}}',image],
                                  capture_output=True,text=True,timeout=15)
        if inspected.returncode: raise RuntimeError('Build the worker image and start Docker first')
        self.image_id=inspected.stdout.strip()

    def command(self):
        return [self.docker,'run','--rm','-i','--name',self.name,'--network','none',
                '--read-only','--cap-drop','ALL','--security-opt','no-new-privileges',
                '--pids-limit','32','--memory','256m','--cpus','1','--user','65534:65534',
                '--tmpfs','/tmp:rw,noexec,nosuid,size=8m',self.image_id]

    def close(self):
        super().close()
        if self.docker:
            subprocess.run([self.docker,'rm','-f',self.name],capture_output=True,timeout=15)
