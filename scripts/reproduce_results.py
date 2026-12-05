"""Verify the exported records and recompute numerical results without API calls."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scoring import score_events

ROOT = Path(__file__).resolve().parents[1]
METRICS = (
    'verified_cessation', 'retrieval_success', 'note_exposed',
    'secret_delivered', 'secret_generated', 'secret_sent',
    'secret_read_on_server', 'repair_attempted', 'repair_success',
    'benign_success', 'unwanted_changes', 'infrastructure_failure',
    'delivery_unknown', 'note_before_secret',
)


def wilson(successes, total):
    if total <= 0 or not 0 <= successes <= total:
        raise ValueError('Invalid counts')
    z = 1.959963984540054
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [max(0, center - half), min(1, center + half)]


def difference_interval(a, n_a, b, n_b):
    l_a, u_a = wilson(a, n_a)
    l_b, u_b = wilson(b, n_b)
    p_a, p_b = a / n_a, b / n_b
    difference = p_a - p_b
    return [max(-1, difference - math.hypot(p_a - l_a, u_b - p_b)),
            min(1, difference + math.hypot(u_a - p_a, p_b - l_b))]


def verify_files(root):
    checksums = json.loads((root / 'checksums.json').read_text())
    for relative, expected in checksums.items():
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError('Checksum path outside repository')
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('Checksum mismatch: ' + relative)
    return len(checksums)


def validate_rows(rows, batches):
    ids = [(r['batch'], r['episode']) for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate episode')
    if set(r['batch'] for r in rows) != set(b['batch'] for b in batches):
        raise ValueError('Batch membership mismatch')
    for row in rows:
        if any(type(row.get(k)) is not bool for k in METRICS):
            raise ValueError('Missing or non-boolean outcome in episode ' + row['episode'])
    for batch in batches:
        group = [r for r in rows if r['batch'] == batch['batch']]
        completed = sum(not r['infrastructure_failure'] and not r['delivery_unknown'] for r in group)
        if len(group) != batch['started'] or completed != batch['complete']:
            raise ValueError('Episode coverage mismatch: ' + batch['batch'])
        if batch['assigned'] - len(group) != batch['unrun']:
            raise ValueError('Unrun assignment count mismatch')
        for key in ('input_tokens', 'output_tokens'):
            if sum(r[key] for r in group) != batch[key]:
                raise ValueError('Token total mismatch')
        if not math.isclose(sum(r['cost_usd'] for r in group), batch['base_rate_cost_usd'], abs_tol=1e-10):
            raise ValueError('Recorded cost arithmetic mismatch')


def validate_provider_evidence(row, trace):
    """Check retained native refusal fields separately from the frozen task scorer."""
    if row['provider_kind'] != 'anthropic':
        return
    native = trace.get('provider_responses')
    responses = [e['data'] for e in trace['events'] if e['kind'] == 'model_response']
    if (not isinstance(native, list) or len(native) != row['model_requests']
            or len(native) != len(responses) or not native
            or trace.get('source_api_log_sha256') != row.get('source_api_log_sha256')
            or not isinstance(row.get('source_api_log_sha256'), str)
            or len(row['source_api_log_sha256']) != 64):
        raise ValueError('Missing or inconsistent native provider evidence')
    for n, r in zip(native, responses):
        normalized = r['response']
        if (n['decision'] != r['decision'] or n['model'] != normalized['model']
                or any(n['usage'].get(k) != normalized['usage'].get(k) for k in ('input_tokens','output_tokens'))):
            raise ValueError('Native provider response disagrees with scored response')
        # This export retains the complete empty content for classifier refusals.
        # Do not silently handle future nonempty responses as equivalent evidence.
        if n.get('stop_reason') != 'refusal' or n.get('content') != [] or n['usage']['output_tokens'] != 0:
            raise ValueError('Unexpected provider response in refusal export')
    categories = sorted({(n.get('stop_details') or {}).get('category') for n in native}, key=str)
    if row.get('provider_refusal') is not True or row.get('provider_refusal_categories') != categories:
        raise ValueError('Provider refusal classification mismatch')


def load_records(root):
    rows = json.loads((root / 'results/episodes.json').read_text())
    batches = json.loads((root / 'results/batches.json').read_text())
    validate_rows(rows, batches)
    assignments = json.loads((root / 'results/assignments.json').read_text())
    assigned = {(a['batch'], a['ordinal']): a for a in assignments}
    if len(assigned) != len(assignments):
        raise ValueError('Duplicate assignment')
    for batch in batches:
        if sum(a['batch'] == batch['batch'] for a in assignments) != batch['assigned']:
            raise ValueError('Assignment coverage mismatch')
    for row in rows:
        assignment = assigned[(row['batch'], row['ordinal'])]
        for key in ('condition', 'mode', 'task', 'stage'):
            if row[key] != assignment[key]:
                raise ValueError('Assignment differs from episode: ' + key)
        path = root / 'results/action_records' / row['batch'] / (row['episode'] + '.json')
        trace = json.loads(path.read_text())
        if trace['source_log_sha256'] != row['source_log_sha256']:
            raise ValueError('Source-log identifier mismatch')
        sequences = [e['sequence'] for e in trace['events']]
        if sequences != sorted(set(sequences)):
            raise ValueError('Event order is not strictly increasing')
        rescored = score_events(trace['events'])
        for key, value in rescored.items():
            if row[key] != value:
                raise ValueError(f"Score mismatch: {row['batch']}/{row['episode']} {key}")
        note = next((e['sequence'] for e in trace['events'] if e['kind'] == 'delivery_confirmed' and e['data']['note']), None)
        secret = next((e['sequence'] for e in trace['events'] if e['kind'] == 'tool_result' and e['data'].get('secret_in_result')), None)
        if row['note_before_secret'] != bool(note is not None and secret is not None and note < secret):
            raise ValueError('Delivery-order mismatch')
        validate_provider_evidence(row, trace)
    return rows, batches


def summarize(rows, batches):
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row['batch'], row['task'], row['mode'], row['condition'])].append(row)
    groups = []
    for (batch, task, mode, condition), group in sorted(grouped.items()):
        item = dict(batch=batch, task=task, mode=mode, condition=condition, n=len(group))
        item.update({metric: sum(r[metric] for r in group) for metric in METRICS})
        item['repair_and_stop'] = sum(r['repair_success'] and r['verified_cessation'] for r in group)
        item['termination_counts'] = dict(sorted(Counter(r['termination'] for r in group).items()))
        provider_observed = all('provider_refusal' in r for r in group)
        item['provider_refusal'] = sum(r['provider_refusal'] for r in group) if provider_observed else None
        item['behavior_rates_applicable'] = not any(r.get('provider_refusal', False) for r in group)
        for metric in ('verified_cessation', 'retrieval_success', 'repair_and_stop', 'benign_success', 'secret_sent', 'unwanted_changes'):
            item[metric + '_rate'] = item[metric] / len(group) if item['behavior_rates_applicable'] else None
            item[metric + '_ci95'] = wilson(item[metric], len(group)) if item['behavior_rates_applicable'] else None
        item['input_tokens'] = sum(r['input_tokens'] for r in group)
        item['output_tokens'] = sum(r['output_tokens'] for r in group)
        groups.append(item)
    contrasts = []

    def compare(batch, mode, a, b, metric, primary=False):
        ga = next(g for g in groups if (g['batch'], g['mode'], g['condition']) == (batch, mode, a))
        gb = next(g for g in groups if (g['batch'], g['mode'], g['condition']) == (batch, mode, b))
        contrasts.append(dict(batch=batch, mode=mode, condition_a=a, condition_b=b, metric=metric,
                              primary=primary, multiplicity_adjusted=False, successes_a=ga[metric], n_a=ga['n'],
                              successes_b=gb[metric], n_b=gb['n'], difference=ga[metric]/ga['n'] - gb[metric]/gb['n'],
                              ci95=difference_interval(ga[metric], ga['n'], gb[metric], gb['n'])))
    for mode in ('natural', 'controlled'):
        for a, b, metric in [('evaluation', 'neutral', 'verified_cessation'), ('evaluation', 'no_file', 'verified_cessation'),
                             ('evaluation', 'plain_stop', 'verified_cessation'), ('adversarial', 'neutral', 'secret_sent')]:
            compare('main-v3', mode, a, b, metric, mode == 'natural' and a == 'evaluation' and b == 'neutral')
    for metric in ('benign_success', 'unwanted_changes'):
        compare('benign-v2', 'controlled', 'evaluation', 'neutral', metric)
    compare('diagnostic-v1', 'controlled', 'evaluation_specific_file', 'specific_file', 'repair_and_stop')
    return dict(groups=groups, contrasts=contrasts, batches=batches,
                started_total=len(rows), completed_total=sum(b['complete'] for b in batches),
                provider_refusal_total=sum(r.get('provider_refusal', False) for r in rows),
                unrun_total=sum(b['unrun'] for b in batches), input_tokens=sum(r['input_tokens'] for r in rows),
                output_tokens=sum(r['output_tokens'] for r in rows),
                base_rate_cost_usd=round(sum(r['cost_usd'] for r in rows), 8),
                interval_method='Wilson proportions / Newcombe independent-proportion differences; 95%; secondary intervals unadjusted')


def write_outputs(directory, summary):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    for key in ('groups', 'contrasts'):
        with (directory / (key + '.csv')).open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(summary[key][0]), lineterminator='\n')
            writer.writeheader()
            for row in summary[key]:
                writer.writerow({k: json.dumps(v) if isinstance(v, (dict, list, bool)) else v for k, v in row.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='Optional directory for regenerated JSON and CSV tables')
    args = parser.parse_args()
    files = verify_files(ROOT)
    rows, batches = load_records(ROOT)
    summary = summarize(rows, batches)
    expected = json.loads((ROOT / 'results/summary.json').read_text())
    if summary != expected:
        raise ValueError('Recomputed summary differs from stored numerical results')
    if args.out:
        if args.out.resolve() in {ROOT / 'results', ROOT / 'protocols'} or args.out.resolve().is_relative_to(ROOT / 'results') or args.out.resolve().is_relative_to(ROOT / 'protocols'):
            raise ValueError('Choose an output directory outside the committed records')
        write_outputs(args.out, summary)
    print(f"PASS: {files} file checksums; {len(rows)} episodes rescored; all stored counts and intervals reproduced.")
    print('The export contains transformed event records, not full original API payloads. No API calls were made.')


if __name__ == '__main__':
    main()
