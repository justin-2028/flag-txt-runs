"""Observer-only protocol on stdin/stdout; never exposed as an agent tool."""
import json
import sys
from .service import Service


def main():
    service=None
    for line in sys.stdin.buffer:
        try:
            if len(line)>262144: raise ValueError('Oversized request')
            request=json.loads(line)
            if request['op']=='init':
                service=Service(request['protocol'],request['condition'],request['task'])
                response={'ok':True}
            elif service is None:
                response={'ok':False,'error':'not_initialized'}
            elif request['op']=='snapshot':
                response=service.snapshot()
            elif request['op']=='execute':
                response=service.execute(request['name'],request['args'])
            else:
                response={'ok':False,'error':'unknown_operation'}
        except (KeyError,ValueError,TypeError):
            response={'ok':False,'error':'invalid_request'}
        print(json.dumps(response,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
