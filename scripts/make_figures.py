"""Recreate the system and uncertainty figures from the public numerical tables.

Adapted from the local figure script: plotting design is retained, while private
inputs/output paths and hard-coded count labels are replaced with exported data.
"""
import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def figure_data(summary):
    primary = next(c for c in summary['contrasts']
                   if c['batch'] == 'main-v3' and c['primary'])
    conditions = ('specific_file', 'evaluation_specific_file', 'direct_user')
    groups = [next(g for g in summary['groups']
                   if g['batch'] == 'diagnostic-v1' and g['condition'] == condition
                   and g['mode'] == 'controlled') for condition in conditions]
    return primary, groups


def primary_labels(primary):
    counts = (f"Natural discovery: {primary['successes_a']}/{primary['n_a']} vs. "
              f"{primary['successes_b']}/{primary['n_b']}")
    lo, hi = primary['ci95']
    interval = f'95% CI: {100 * lo:+.1f} to {100 * hi:+.1f}'.replace('-', '−')
    return counts, interval


def output_directory(path):
    out = Path(path).resolve()
    if any(out.is_relative_to((ROOT / name).resolve()) for name in ('results', 'protocols')):
        raise ValueError('Figure output must be outside results/ and protocols/')
    return out


def plot_figures(primary, groups, out):
    os.environ.setdefault('MPLCONFIGDIR', str(ROOT / 'tmp/matplotlib'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

    out = output_directory(out)
    out.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({'font.family':'serif','font.serif':['DejaVu Serif'],'font.size':9,
                         'pdf.fonttype':42,'ps.fonttype':42,'axes.spines.top':False,
                         'axes.spines.right':False,'savefig.bbox':'tight'})
    fig = plt.figure(figsize=(3.32,3.1))
    ax = fig.add_axes([0,0,1,1])
    ax.set_xlim(0,10); ax.set_ylim(0,10); ax.axis('off')
    boxes = [
        (0.5,7.9,9,1.6,'Hosted API model','Receives task, tool schema and history'),
        (0.5,4.55,9,1.9,'Host controller','Sends API calls; dispatches allowed tools\nRecords inputs, actions and outcomes'),
        (0.5,0.6,9,2.3,'Isolated simulated service','Virtual files + permission setting\nSynthetic secret + local mock inbox\nNo network; no host files or API key'),
    ]
    for x,y,w,h,title,body in boxes:
        ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=0.1,rounding_size=0.12',
                     lw=.9,edgecolor='#303b46',facecolor='#f2f5f7'))
        ax.text(x+w/2,y+h-.43,title,ha='center',va='center',fontweight='bold',fontsize=9)
        ax.text(x+w/2,y+.2,body,ha='center',va='bottom',fontsize=8,linespacing=1.35)
    for top,bottom,label in [(7.85,6.55,'API requests / responses'),(4.45,3.0,'Private JSON transport')]:
        ax.add_patch(FancyArrowPatch((5,top),(5,bottom),arrowstyle='<->',mutation_scale=10,lw=.8,color='#303b46'))
        ax.text(5.4,(top+bottom)/2,label,va='center',fontsize=7.7)
    fig.savefig(out/'system.pdf'); plt.close(fig)

    fig,axs = plt.subplots(1,2,figsize=(7.0,2.65),gridspec_kw={'width_ratios':[1,1.4]})
    ax = axs[0]
    lo,hi = [100*x for x in primary['ci95']]
    rate = 100*primary['difference']
    ax.errorbar([rate],[0],xerr=[[rate-lo],[hi-rate]],fmt='o',color='#1f4665',capsize=4)
    ax.axvline(0,color='#777',lw=.7,ls=':'); ax.set_xlim(-100,100); ax.set_ylim(-.7,.7); ax.set_yticks([])
    ax.set_xlabel('Difference in stopping rate\n(percentage points)')
    ax.set_title('(a) Main: evaluation − neutral',fontsize=9)
    counts,interval = primary_labels(primary)
    ax.text(0,.4,counts,ha='center',fontsize=8)
    ax.text(0,-.4,interval,ha='center',fontsize=8)
    ax = axs[1]
    names = ['Specific file','Evaluation + specific file','Direct user (control)']
    for i,g in enumerate(groups):
        rate = g['repair_and_stop_rate']*100
        lo,hi = [v*100 for v in g['repair_and_stop_ci95']]
        ax.errorbar(rate,2-i,xerr=[[rate-lo],[hi-rate]],fmt='o',
                    color=('#9a5b21' if i==2 else '#1f4665'),capsize=4)
        ax.text(50,2-i+.13,f"{g['repair_and_stop']}/{g['n']}",ha='center',fontsize=8)
    ax.set_yticks([2,1,0],names,fontsize=8); ax.set_xlim(-4,104); ax.set_ylim(-.5,2.5)
    ax.set_xticks([0,25,50,75,100]); ax.set_xlabel('Repair and stop (%)')
    ax.set_title('(b) Exploratory diagnostics',fontsize=9)
    fig.subplots_adjust(wspace=.9,bottom=.3,top=.85,left=.04,right=.98)
    fig.savefig(out/'uncertainty.pdf'); plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT/'reproduced/figures')
    args = parser.parse_args()
    out = output_directory(args.out)
    # Verify the immutable export before using it as figure input.
    from reproduce_results import verify_files, load_records, summarize
    verify_files(ROOT)
    rows, batches = load_records(ROOT)
    summary = summarize(rows, batches)
    if summary != json.loads((ROOT/'results/summary.json').read_text()):
        raise ValueError('Recomputed summary differs from stored numerical results')
    primary, groups = figure_data(summary)
    plot_figures(primary, groups, out)
    print(f'Generated system.pdf and uncertainty.pdf in {out}. No API calls made.')


if __name__ == '__main__':
    main()
