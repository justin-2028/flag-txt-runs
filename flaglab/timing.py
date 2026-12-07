"""Advisory pilot timing; never changes the experiment or stops a batch."""
import math
from .protocol import make_schedule


def summarize_pilot(protocol, samples):
    if not samples:
        raise ValueError('At least one completed attempt is needed for a timing estimate')
    durations = [s['duration_seconds'] for s in samples]
    if any(not math.isfinite(d) or d < 0 for d in durations):
        raise ValueError('Invalid episode duration')
    total = sum(len(make_schedule(protocol, stage, 120)) for stage in ('pilot', 'main', 'benign'))
    elapsed = sum(durations)
    mean = elapsed / len(samples)
    result = dict(completed_pilot_attempts=len(samples), planned_study_attempts=total,
                  observed_mean_seconds=mean, observed_pilot_minutes=elapsed/60,
                  all_conditions_observed=False, projected_model_minutes=None,
                  projected_remaining_model_minutes=None, planning_minutes_with_margin=None,
                  margin_minutes=20,
                  caution='A planning estimate, not a confidence interval or guarantee. The first eight pilot attempts are capability checks only. Setup, gaps between stages, and future latency can differ. Timing does not certify the capability gate.')
    if any(s.get('infrastructure_failure') or s.get('termination') in
           ('provider_error', 'worker_error', 'model_version_changed', 'budget_limit',
            'interrupted', 'not_run', 'incomplete_record') for s in samples):
        result['pace'] = 'resolve_failed_attempt_first'
        return result
    cells = {(s['task'], s['mode'], s['condition']): s['duration_seconds']
             for s in samples if not s.get('gate')}
    future = make_schedule(protocol, 'main', 120) + make_schedule(protocol, 'benign', 120)
    full = len(samples) == 20 and all((a['task'], a['mode'], a['condition']) in cells for a in future)
    remaining = (sum(cells[(a['task'], a['mode'], a['condition'])] for a in future)
                 if full else (total-len(samples))*mean)
    result.update(all_conditions_observed=full, projected_remaining_model_minutes=remaining/60,
                  projected_model_minutes=(elapsed+remaining)/60,
                  planning_minutes_with_margin=(elapsed+remaining)/60+20,
                  method='condition-weighted full pilot' if full else 'initial pilot mean; limited coverage')
    planning = result['planning_minutes_with_margin']
    result['pace'] = ('within_two_hours' if planning <= 120 else
                      'within_three_hours' if planning <= 180 else 'recalibration_needed')
    return result


def format_checkpoint(report):
    prefix = f"TIMING CHECK after {report['completed_pilot_attempts']} pilot attempts: "
    if report['pace'] == 'resolve_failed_attempt_first':
        return prefix + 'resolve the failed attempt before trusting a completion estimate.'
    label = {'within_two_hours': 'on pace for two hours',
             'within_three_hours': 'on pace for three hours',
             'recalibration_needed': 'likely over three hours; review timing before starting main'}[report['pace']]
    return (prefix + f"{report['observed_mean_seconds']:.0f}s/attempt observed; "
            f"all {report['planned_study_attempts']} model attempts projected at "
            f"{report['projected_model_minutes']:.0f}min "
            f"({report['planning_minutes_with_margin']:.0f}min with a 20min planning margin): {label}. "
            'Provisional, not guaranteed. Timing details saved to timing.json.')
