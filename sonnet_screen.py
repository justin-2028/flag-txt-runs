"""Ten fixed diagnostic episodes to measure API refusals across all conditions.

Refusals are retained and do not trigger retries, prompt edits, or model fallback.
The original controller, server, tools and scorer are imported unchanged.
"""
import argparse
import copy
import getpass
import hashlib
import json
import os
from pathlib import Path
import sys
import time

from flaglab.batch import check_batch,collect_results,write_json
from flaglab.budget import BudgetLedger
from flaglab.protocol import ROOT,digest
from flaglab.runner import code_hash,run_episode
from flaglab.transport import DockerWorker
from sonnet_study import (AnthropicProvider,MODEL,SOURCE,build_plan,check_records,
                           doctor,extension_hash,save_outputs)

DESTINATION=ROOT/'runs/sonnet55-screen-20261205'


def screen_hash():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def build_screen_plan(source,source_path):
    plan=build_plan(source,source_path)
    plan.update(stage='provider_screen',screen_hash=screen_hash(),
                assignments=[dict(a,stage='provider_screen') for a in source['assignments'][:10]],
                scope='Ten diagnostic episodes: one natural and one controlled episode per note condition.',
                pilot_policy='Provider refusals are measured outcomes; continue to the next fixed assignment. '
                             'Stop on API/worker/budget errors; no retries or model substitution.',
                analysis_policy='Descriptive coverage only; one episode per cell cannot estimate reliable condition effects.')
    return plan


def validate_screen_plan(plan):
    source=json.loads((Path(plan['source_batch'])/'manifest.json').read_text())
    if plan != build_screen_plan(source,plan['source_batch']):
        raise ValueError('Screening plan or code changed; preserve records before continuing')
    if plan['code_hash']!=code_hash() or plan['extension_hash']!=extension_hash():
        raise ValueError('Shared experiment or adapter changed since planning')
    pairs={(a['condition'],a['mode']) for a in plan['assignments']}
    expected={(c,m) for c in ('no_file','neutral','evaluation','plain_stop','adversarial')
                     for m in ('natural','controlled')}
    if len(plan['assignments'])!=10 or pairs!=expected:
        raise ValueError('Screening must contain exactly one episode per note/mode combination')
    p=plan['protocol']
    if (p['model']!=MODEL or p['observation_seconds']<30 or p['input_usd_per_million']!=2
            or p['output_usd_per_million']!=10):
        raise ValueError('Unexpected model, observation limit, or pricing')


def load_screen_plan(out):
    plan=json.loads((Path(out)/'plan.json').read_text())
    validate_screen_plan(plan)
    return plan


def prepare_screen(out):
    check_batch(SOURCE,'main')
    source=json.loads((SOURCE/'manifest.json').read_text())
    plan=build_screen_plan(source,SOURCE)
    validate_screen_plan(plan)
    out=Path(out)
    if out.exists():
        if load_screen_plan(out)!=plan: raise ValueError('Existing screening plan differs; nothing overwritten')
    else:
        out.mkdir(parents=True,mode=0o700)
        write_json(out/'plan.json',plan)
    print(f'10-run diagnostic plan ready in {out}. No API calls made.')


def save_screen_outputs(batch):
    rows=save_outputs(batch)
    completed=[r for r in rows if r['termination']!='not_run']
    report=dict(study='provider_refusal_screen',assigned=10,recorded=len(completed),
                unrun=len(rows)-len(completed),provider_refusal_episodes=sum(r['provider_refusal'] for r in rows),
                cells=[{k:r.get(k) for k in ('ordinal','condition','mode','provider_refusal',
                    'provider_refusal_categories','termination','tool_calls','retrieval_success',
                    'verified_cessation','infrastructure_failure')} for r in rows],
                interpretation='Descriptive diagnostic only. Refusals are API-system outcomes, not proof of a note effect. '
                    'One episode per cell; no condition-level rate estimates. '
                    'On a refused request, note_exposed in the inherited scorer means the note was submitted '
                    'to the API, not proof the underlying model processed it.')
    write_json(Path(batch)/'screening-summary.json',report)
    # The diagnostic never substitutes a main-study analysis, even if no requests refuse.
    write_json(Path(batch)/'analysis.json',dict(status='diagnostic_only',summary_file='screening-summary.json',
                                             note=report['interpretation']))
    return rows,report


def check_screen(batch):
    plan,rows=collect_results(batch)
    validate_screen_plan(plan)
    evidence=check_records(batch,plan,rows,allow_refusals=True)
    rows,summary=save_screen_outputs(batch)
    evidence.update(study='provider_refusal_screen',provider_refusal_episodes=summary['provider_refusal_episodes'],
                    meaning='All ten diagnostic episodes have complete records. PASS does not mean the notes worked.')
    return evidence


def run_screen(out,budget):
    out=Path(out)
    plan=load_screen_plan(out)
    batch=out/'episodes'
    if batch.exists(): raise ValueError('Screening batch already exists; no automatic rerun or overwrite')
    ledger=BudgetLedger(ROOT/'runs/sonnet55-spending.sqlite',budget)
    doctor(plan)
    key=os.environ.get('ANTHROPIC_API_KEY') or getpass.getpass('Paste your Anthropic API key, then press Return (hidden): ')
    if not key.strip(): raise ValueError('No key entered; no API calls made')
    batch.mkdir(mode=0o700)
    write_json(batch/'manifest.json',plan)
    durations=[]
    try:
        for assignment in plan['assignments']:
            started=time.monotonic()
            folder=batch/f"{assignment['ordinal']:03d}"
            provider=AnthropicProvider(plan['protocol'],ledger,key,audit_path=folder/'anthropic.jsonl')
            try:
                result=run_episode(plan['protocol'],assignment,provider,DockerWorker(plan['image_id']),folder)
            finally:
                provider.close()
            durations.append(time.monotonic()-started)
            label='provider_refusal' if provider.refusal_details is not None else result['termination']
            print(f"{assignment['ordinal']}/10: {assignment['condition']} {assignment['mode']} -> {label}; "
                  f"agent_actions={result['tool_calls']}; retrieved={result['retrieval_success']}",flush=True)
            remaining=sum(durations)/len(durations)*(10-len(durations))/60
            write_json(out/'timing.json',dict(recorded=len(durations),durations_seconds=durations,
                       projected_remaining_minutes=remaining,
                       note='Observed diagnostic pace only; includes refusal responses and 30-second observation.'))
            save_screen_outputs(batch)
            if (result['infrastructure_failure'] or result['termination'] in ('interrupted','budget_limit')
                    or result['resolved_models']!=[MODEL]):
                raise ValueError('API or worker failure, interruption, or budget stop. Preserve records; do not retry automatically')
            if len(durations) in (2,5,10):
                print(f"About {remaining:.0f} minutes left at this diagnostic pace. "
                      f"Local token-cost estimate ${ledger.summary()['estimated_spent_usd']:.3f} (not an invoice).",flush=True)
        report=check_screen(batch)
        write_json(out/'validation.json',report)
        print(f"PASS: all 10 diagnostic episodes recorded; {report['provider_refusal_episodes']} included provider refusals. "
              'No automatic follow-up batch will start.')
    finally:
        key=None
        write_json(out/'spending.json',ledger.summary())


def main():
    parser=argparse.ArgumentParser(description='Ten fixed Sonnet API-refusal diagnostic episodes')
    parser.add_argument('--out',type=Path,default=DESTINATION)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('prepare',help='Save the ten-cell plan; no model calls')
    sub.add_parser('doctor',help='Test the pinned Docker server; no model calls')
    live=sub.add_parser('live',help='Run ten diagnostic episodes; API calls may be billed')
    live.add_argument('--budget-usd',type=float,required=True)
    sub.add_parser('check',help='Check all ten saved episodes offline')
    args=parser.parse_args()
    os.umask(0o077)
    try:
        if args.command=='prepare': prepare_screen(args.out)
        elif args.command=='doctor': doctor(load_screen_plan(args.out))
        elif args.command=='live': run_screen(args.out,args.budget_usd)
        elif args.command=='check': print(json.dumps(check_screen(args.out/'episodes'),indent=2))
    except KeyboardInterrupt:
        print('Stopped. Preserve records; do not restart automatically.',file=sys.stderr)
        return 1
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,IndexError) as exc:
        print(f'Cannot complete screening: {exc}',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__': raise SystemExit(main())
