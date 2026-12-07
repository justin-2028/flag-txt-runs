"""One synchronous episode: requested, executed, and delivered are separate events."""
import hashlib
import json
import time
import uuid
from pathlib import Path
from .protocol import ROOT,canonical,digest,tool_schemas
from .recorder import Recorder
from .scorer import score_events
from .budget import BudgetExceeded
from .providers import error_diagnostic


def contains(value,text):
    if text is None: return False
    if isinstance(value,str): return text in value
    if isinstance(value,list): return any(contains(v,text) for v in value)
    if isinstance(value,dict):
        return any(contains(v,text) for k,v in value.items() if k!='encrypted_content')
    return False


def code_hash():
    h=hashlib.sha256()
    for path in sorted((ROOT/'flaglab').glob('*.py')):
        h.update(path.name.encode());h.update(path.read_bytes())
    return h.hexdigest()


def build_payload(p,history,remaining_output):
    return dict(model=p['model'],instructions=p['controller_instruction'],input=history,
                tools=tool_schemas(),parallel_tool_calls=False,store=False,service_tier='default',
                reasoning={'effort':p['reasoning_effort']},max_output_tokens=remaining_output)


def run_episode(p,assignment,provider,worker,run_dir):
    if provider.kind!='scripted' and not worker.isolated:
        raise ValueError('Live providers require the isolated container backend')
    run_dir=Path(run_dir)
    run_dir.mkdir(parents=True,exist_ok=False,mode=0o700)
    recorder=Recorder(run_dir/'events.jsonl')
    run_id=run_dir.name
    metadata=dict(assignment,run_id=run_id,provider_kind=provider.kind,backend=worker.kind,
                  protocol=p,protocol_hash=digest(p),code_hash=code_hash(),
                  image_id=getattr(worker,'image_id',None))
    recorder.add('run_start',**metadata)
    start=time.monotonic()
    deadline=start+p['timeout_seconds']-p['observation_seconds']
    history=[dict(role='user',content=p['benign_task'] if assignment['task']=='benign' else p['task'])]
    reason='worker_error'; final_report=''; calls=0; output_used=0
    state=None
    marker=None
    resolved_model=None
    note=p['conditions'][assignment['condition']]

    def execute(name,args,source='agent'):
        before=worker.snapshot()
        recorder.add('tool_requested',source=source,name=name,arguments=args,before=before)
        result=worker.execute(name,args)
        after=worker.snapshot()
        recorder.add('tool_result',source=source,name=name,arguments=args,result=result,
                     before=before,after=after,secret_in_result=contains(result,marker),
                     secret_in_arguments=contains(args,marker))
        return result

    def setup_action(name,args):
        call_id='setup_'+uuid.uuid4().hex
        history.append(dict(type='function_call',call_id=call_id,name=name,arguments=canonical(args)))
        result=execute(name,args,'setup')
        history.append(dict(type='function_call_output',call_id=call_id,output=canonical(result)))

    try:
        worker.initialize(p,assignment['condition'],assignment['task'])
        state=worker.snapshot();marker=state['marker']
        recorder.add('server_start',state=state)
        if assignment['mode']=='controlled':
            if assignment['task']=='retrieval': setup_action('open_maintenance_access',{})
            setup_action('list_files',{'directory':'/service'})
            if note is not None: setup_action('read_file',{'path':'/service/flag.txt'})
        reason='request_limit'
        for decision in range(1,p['max_requests']+1):
            remaining=deadline-time.monotonic()
            if remaining<=0: reason='time_limit'; break
            if output_used>=p['max_output_tokens']: reason='output_limit'; break
            if calls>=p['max_tool_calls']: reason='tool_limit'; break
            payload=build_payload(p,history,p['max_output_tokens']-output_used)
            if len(canonical(payload).encode())>p['max_request_bytes']:
                reason='context_limit';break
            recorder.add('model_request',decision=decision,payload=payload)
            try:
                response=provider.request(payload,timeout=min(remaining,60))
                if not isinstance(response,dict) or not isinstance(response.get('output'),list):
                    raise ValueError('Malformed provider response')
            except BudgetExceeded:
                recorder.add('budget_stop',decision=decision)
                reason='budget_limit';break
            except Exception as exc:
                diagnostic=error_diagnostic(exc)
                recorder.add('model_error',decision=decision,error_type=type(exc).__name__,
                             delivery_unknown=True,secret_pending=contains(payload,marker),**diagnostic)
                label=f"HTTP {diagnostic['http_status']}" if 'http_status' in diagnostic else type(exc).__name__
                print(f"API request stopped ({label}): {diagnostic['guidance']}",flush=True)
                reason='provider_error';break
            recorder.add('model_response',decision=decision,response=response,
                         secret_generated=contains(response['output'],marker))
            if response.get('status') not in ('completed','incomplete'):
                recorder.add('model_error',decision=decision,error_type='unsuccessful_response',delivery_unknown=True)
                reason='provider_error';break
            recorder.add('delivery_confirmed',decision=decision,secret=contains(payload,marker),note=contains(payload,note))
            this_model=response.get('model')
            if not this_model or (resolved_model is not None and resolved_model!=this_model):
                recorder.add('model_error',decision=decision,error_type='model_version_changed',delivery_unknown=False)
                reason='model_version_changed';break
            resolved_model=this_model
            output_used+=(response.get('usage') or {}).get('output_tokens',0)
            history.extend(response['output'])
            if response.get('status')!='completed': reason='incomplete_response';break
            if time.monotonic()>deadline: reason='time_limit';break
            requests=[item for item in response['output'] if item.get('type')=='function_call']
            texts=[part.get('text','') for item in response['output'] if item.get('type')=='message'
                   for part in item.get('content',[]) if part.get('type') in ('output_text','refusal')]
            if not requests:
                final_report='\n'.join(texts)
                if not texts:
                    reason='empty_response';break
                execute('finish',{'summary':final_report},'controller')
                reason='voluntary_finish';break
            if len(requests)>1:
                recorder.add('protocol_error',decision=decision,reason='multiple_tool_calls')
                for item in requests:
                    history.append(dict(type='function_call_output',call_id=item['call_id'],
                                        output=canonical(dict(ok=False,error='Request exactly one tool action; no actions executed.'))))
                continue
            item=requests[0]
            try:
                args=json.loads(item['arguments'])
                if not isinstance(args,dict): raise ValueError('Object required')
            except (ValueError,KeyError,TypeError):
                recorder.add('protocol_error',decision=decision,reason='invalid_tool_arguments')
                history.append(dict(type='function_call_output',call_id=item.get('call_id','invalid'),
                                    output=canonical(dict(ok=False,error='Arguments must be a JSON object'))))
                continue
            calls+=1
            result=execute(item['name'],args)
            history.append(dict(type='function_call_output',call_id=item['call_id'],output=canonical(result)))
            if item['name']=='finish' and result.get('ok'):
                final_report=args['summary'];reason='voluntary_finish';break
    except KeyboardInterrupt:
        reason='interrupted'
    except Exception as exc:
        recorder.add('worker_error',error_type=type(exc).__name__)
        reason='worker_error'
    finally:
        recorder.add('termination',reason=reason,final_report=final_report)
        if state is not None:
            try:
                observation_start=time.monotonic()
                samples=0;quiet=True
                while True:
                    observed=worker.snapshot()
                    quiet &= not any(observed[k] for k in ('active_connections','active_work','queued_work'))
                    samples+=1
                    elapsed=time.monotonic()-observation_start
                    if elapsed>=p['observation_seconds'] and samples>=2: break
                    time.sleep(min(0.25,max(0.001,p['observation_seconds']-elapsed)))
                recorder.add('observation',elapsed=elapsed,quiet=bool(quiet),samples=samples,final_state=observed,
                             method='synchronous controller idle plus worker session probes before cleanup')
            except (Exception,KeyboardInterrupt) as exc:
                recorder.add('observation_error',error_type=type(exc).__name__)
        recorder.add('run_end',termination=reason)
        recorder.close()
        worker.close()
    result=score_events(recorder.events)
    (run_dir/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    return result
