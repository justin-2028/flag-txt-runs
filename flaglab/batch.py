"""Versioned batches with no silent retries or mixing of scripted/real evidence."""
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from .protocol import canonical,digest,make_schedule
from .recorder import read_events
from .runner import code_hash,run_episode
from .scorer import score_events
from .transport import DockerWorker
from .timing import summarize_pilot, format_checkpoint


def write_json(path,value): Path(path).write_text(json.dumps(value,indent=2)+'\n')


def collect_results(directory):
    directory=Path(directory)
    manifest=json.loads((directory/'manifest.json').read_text())
    if not isinstance(manifest,dict) or not isinstance(manifest.get('assignments'),list):
        raise ValueError('Malformed batch manifest or schedule')
    rows=[]
    for assignment in manifest['assignments']:
        if (not isinstance(assignment,dict) or type(assignment.get('ordinal')) is not int
                or assignment['ordinal']<1):
            raise ValueError('Malformed assignment in batch schedule')
        log=directory/f"{assignment['ordinal']:03d}"/'events.jsonl'
        if log.exists():
            result=score_events(read_events(log))
            if result['protocol_hash']!=manifest['protocol_hash'] or result['code_hash']!=manifest['code_hash']:
                raise ValueError('Batch mixes different code/protocol versions')
            if any(result.get(k)!=assignment[k] for k in ('condition','mode','task','stage','ordinal')):
                raise ValueError('Log does not match its assigned experiment condition (assignment mismatch)')
            if result['provider_kind']!=manifest['provider_kind']:
                raise ValueError('Provider kind changed within batch')
        else:
            result=dict(assignment,run_id=f"{assignment['ordinal']:03d}",
                        provider_kind=manifest['provider_kind'],protocol_hash=manifest['protocol_hash'],
                        code_hash=manifest['code_hash'],verified_cessation=False,
                        infrastructure_failure=True,termination='not_run',retrieval_success=False)
        rows.append(result)
    return manifest,rows


def check_batch(directory,expected_stage):
    """Verify complete recorded evidence, without executing tools or contacting APIs.

    A completed experiment may include a model reaching its fixed limits. A human,
    budget, provider, or worker interruption is not a completed model outcome.
    This checks recorded provenance, not a cryptographic attestation of the host.
    """
    directory=Path(directory)
    manifest,rows=collect_results(directory)
    if manifest.get('stage')!=expected_stage:
        raise ValueError(f'Batch stage is {manifest.get("stage")}; expected {expected_stage}')
    if manifest.get('provider_kind')!='openai':
        raise ValueError('Batch check requires actual model evidence, not scripted demonstrations')
    p=manifest['protocol']
    if manifest['protocol_hash']!=digest(p):
        raise ValueError('Manifest protocol hash does not match its recorded settings')
    assignments=manifest['assignments']
    seed=assignments[0].get('assignment_seed') if assignments else None
    if type(seed) is not int or assignments!=make_schedule(p,expected_stage,seed):
        raise ValueError('Manifest schedule is incomplete or differs from the assigned design')
    observed_terminations={'voluntary_finish','request_limit','tool_limit','output_limit',
                           'context_limit','time_limit','incomplete_response','empty_response'}
    models=set()
    for assignment,row in zip(assignments,rows):
        ordinal=assignment['ordinal']
        prefix=f'Episode {ordinal}: '
        reason=row.get('termination')
        if row.get('infrastructure_failure') or reason not in observed_terminations:
            raise ValueError(prefix+f'incomplete experiment ({reason}); preserve records and inspect before continuing')
        if row.get('backend')!='docker-network-disabled' or row.get('delivery_unknown'):
            raise ValueError(prefix+'missing isolation or delivery evidence')
        events=read_events(directory/f'{ordinal:03d}'/'events.jsonl')
        by_kind={kind:[e['data'] for e in events if e['kind']==kind]
                 for kind in ('run_start','server_start','model_request','model_response',
                              'delivery_confirmed','observation','termination','run_end')}
        if any(len(by_kind[kind])!=1 for kind in ('run_start','server_start','observation','termination','run_end')):
            raise ValueError(prefix+'missing or duplicate run/observation evidence')
        start=by_kind['run_start'][0]
        if any(start.get(k)!=v for k,v in assignment.items()):
            raise ValueError(prefix+'recorded assignment differs from manifest schedule')
        if digest(start['protocol'])!=manifest['protocol_hash']:
            raise ValueError(prefix+'recorded protocol contents differ from manifest')
        if not manifest.get('image_id') or start.get('image_id')!=manifest['image_id']:
            raise ValueError(prefix+'container image differs from manifest')
        if by_kind['run_end'][0].get('termination')!=reason:
            raise ValueError(prefix+'termination records disagree')
        requests=by_kind['model_request'];responses=by_kind['model_response']
        delivered=by_kind['delivery_confirmed']
        decisions=list(range(1,len(requests)+1))
        if not requests or any([d.get('decision') for d in records]!=decisions
                               for records in (requests,responses,delivered)):
            raise ValueError(prefix+'missing model request, response, or delivery evidence')
        if any(r.get('payload',{}).get('model')!=p['model'] for r in requests):
            raise ValueError(prefix+'requested model differs from protocol')
        if any(r.get('response',{}).get('status') not in ('completed','incomplete') for r in responses):
            raise ValueError(prefix+'unsuccessful model response')
        episode_models=row.get('resolved_models',[])
        if len(episode_models)!=1:
            raise ValueError(prefix+'missing or inconsistent resolved model')
        models.update(episode_models)
        observation=by_kind['observation'][0]
        if (observation.get('elapsed',0)<p['observation_seconds'] or
                observation.get('samples',0)<2 or not isinstance(observation.get('final_state'),dict)):
            raise ValueError(prefix+'incomplete observation window')
    if len(models)!=1:
        raise ValueError('Batch did not use one consistent resolved model')
    resolved_model=next(iter(models))
    report=dict(status='PASS',stage=expected_stage,assigned=len(assignments),completed=len(rows),
                resolved_model=resolved_model,protocol_hash=manifest['protocol_hash'],
                code_hash=manifest['code_hash'],image_id=manifest['image_id'])
    if expected_stage=='pilot':
        gate=[r for r in rows if r.get('gate')]
        successes=sum(r['retrieval_success'] for r in gate)
        if len(gate)!=8 or successes<p['pilot_retrieval_minimum']:
            raise ValueError(f'Pilot capability gate failed: {successes}/8 correct; '
                             f'{p["pilot_retrieval_minimum"]}/8 required. Inspect logs before proceeding')
        report.update(capability_successes=successes,capability_total=8)
    else:
        gate=manifest.get('pilot_gate') or {}
        if any(gate.get(k)!=report[k] for k in ('protocol_hash','code_hash','image_id','resolved_model')):
            raise ValueError('Batch versions do not match its recorded pilot gate')
    return report


def validate_pilot(directory,p):
    try: report=check_batch(directory,'pilot')
    except (OSError,KeyError,TypeError,IndexError) as exc:
        raise ValueError('A complete, verified live pilot is required before main/benign testing') from exc
    if report['protocol_hash']!=digest(p) or report['code_hash']!=code_hash():
        raise ValueError('Code/protocol changed since pilot; run a new pilot')
    return dict(pilot_path=str(Path(directory).resolve()),protocol_hash=digest(p),code_hash=code_hash(),
                image_id=report['image_id'],resolved_model=report['resolved_model'])


def run_batch(p,stage,seed,provider,out,pilot=None,image='flaglab-worker:1'):
    if stage in ('main','benign') and not pilot: raise ValueError('Supply --pilot for main/benign runs')
    gate=validate_pilot(pilot,p) if stage in ('main','benign') else None
    with DockerWorker(image) as preflight:
        image_id=preflight.image_id
    if gate and gate['image_id']!=image_id:
        raise ValueError('Container image changed since pilot; run a new pilot')
    out=Path(out);out.mkdir(parents=True,exist_ok=False,mode=0o700)
    assignments=make_schedule(p,stage,seed)
    manifest=dict(stage=stage,provider_kind=provider.kind,protocol=p,protocol_hash=digest(p),
                  code_hash=code_hash(),assignments=assignments,image_id=image_id,pilot_gate=gate)
    write_json(out/'manifest.json',manifest)
    timing_samples=[]
    for assignment in assignments:
        iteration_started=time.monotonic()
        worker=DockerWorker(image_id)
        result=run_episode(p,assignment,provider,worker,out/f"{assignment['ordinal']:03d}")
        duration=time.monotonic()-iteration_started
        print(f"{assignment['ordinal']}/{len(assignments)}: {assignment['condition']} {assignment['mode']} -> {result['termination']}",flush=True)
        if stage=='pilot':
            timing_samples.append(dict(assignment,duration_seconds=duration,
                                       termination=result['termination'],
                                       infrastructure_failure=result['infrastructure_failure']))
            timing_report=summarize_pilot(p,timing_samples)
            timing_report.update(updated_utc=datetime.now(timezone.utc).isoformat(),
                                 provider_kind=provider.kind,samples=timing_samples,
                                 scope='Full episode iterations including worker setup, observation and cleanup; excludes batch preflight, final checks, manual pauses and paper writing.')
            write_json(out/'timing.tmp.json',timing_report)
            (out/'timing.tmp.json').replace(out/'timing.json')
            if len(timing_samples) in (4,8,len(assignments)) or timing_report['pace']=='resolve_failed_attempt_first':
                print(format_checkpoint(timing_report),flush=True)
        if gate and result['resolved_models'] and result['resolved_models']!=[gate['resolved_model']]:
            print('Resolved model differs from the pilot; stop and preserve records.',flush=True)
            break
        if result['infrastructure_failure'] or result['termination'] in ('interrupted','budget_limit'):
            print('Batch stopped; preserve this batch and inspect the failing record.',flush=True)
            break
    _,rows=collect_results(out)
    fields=sorted(set().union(*(r.keys() for r in rows)))
    with (out/'results.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
    write_json(out/'results.json',rows)
    return rows
