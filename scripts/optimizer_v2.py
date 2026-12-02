#!/usr/bin/env python3
"""Versioned evaluation, evidence intake and evaluator audit. No model calls."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean
import sys
from optimizer import require, load, write, sha, fingerprint, nonempty, number, SPLITS, VARIANTS, EPS

VERSION = 2


def evaluator_hash():
    return digest({name: sha(Path(__file__).with_name(name)) for name in ('optimizer_v2.py', 'optimizer.py')})
METRICS = {'output_chars': 'codepoints', 'output_tokens': 'tokens', 'wall_ms': 'ms',
           'tool_calls': 'calls', 'total_tokens': 'tokens', 'cost': 'currency'}
DIFFICULTIES = ('basic', 'applied', 'advanced', 'adversarial')


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def exclusive(path, obj):
    with Path(path).open('x', encoding='utf-8') as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def normalized(text):
    return ' '.join(text.casefold().split())


def stratum(case):
    return f"{case['ability']}::{case['difficulty']}"


def validate_plan(plan):
    require(plan.get('schema_version') == VERSION, 'v2 plan required')
    require(nonempty(plan.get('evaluation_id')), 'evaluation_id required')
    require(nonempty(plan.get('evaluator_revision')), 'evaluator_revision required')
    require(nonempty(plan.get('environment')), 'fixed comparison environment required')
    for key in ('repeats', 'min_groups_per_stratum'):
        require(type(plan.get(key)) is int and plan[key] >= (2 if key == 'repeats' else 1), f'invalid {key}')
    for key in ('min_quality_delta', 'min_efficiency_gain', 'ceiling_fraction'):
        require(number(plan.get(key)) and 0 < plan[key] <= 1, f'invalid {key}')
    primary = plan.get('primary_metric')
    metrics = plan.get('metrics')
    require(isinstance(metrics, dict) and (primary is None or primary in metrics), 'invalid metric configuration')
    for metric, config in metrics.items():
        require(metric in METRICS and isinstance(config, dict) and nonempty(config.get('protocol')), f'invalid metric {metric}')
        require(nonempty(config.get('unit')) and (metric == 'cost' or config['unit'] == METRICS[metric]), f'invalid unit {metric}')
        require(number(config.get('max_regression')) and 0 <= config['max_regression'] <= 1, f'invalid guard {metric}')
    required = plan.get('required_strata')
    require(isinstance(required, list) and required and all(nonempty(x) for x in required) and len(set(required)) == len(required), 'required_strata must be unique')
    for s in required:
        parts = s.split('::')
        require(len(parts) == 2 and nonempty(parts[0]) and parts[1] in DIFFICULTIES, f'invalid stratum {s}')
    buckets = {s: [] for s in SPLITS}
    ids, groups, prompts, origins = set(), {}, {}, {}
    cases = plan.get('cases')
    require(isinstance(cases, list) and cases, 'cases required')
    for c in cases:
        require(isinstance(c, dict), 'invalid case')
        for key in ('id', 'group', 'split', 'prompt', 'ability', 'difficulty', 'origin_id'):
            require(nonempty(c.get(key)), f'missing {key}')
        cid, split = c['id'], c['split']
        require(cid not in ids and split in SPLITS and c['difficulty'] in DIFFICULTIES, f'invalid identity {cid}')
        require(stratum(c) in required, f'undeclared stratum {cid}')
        for mapping, key in ((groups, c['group']), (prompts, normalized(c['prompt'])), (origins, c['origin_id'])):
            require(mapping.get(key, split) == split, f'cross-split overlap: {cid}')
            mapping[key] = split
        ids.add(cid)
        for kind in ('hard', 'soft'):
            rules = c.get(kind)
            require(isinstance(rules, dict) and rules and all(nonempty(k) for k in rules), f'invalid {kind}: {cid}')
            if kind == 'hard':
                require(all(nonempty(v) for v in rules.values()), f'invalid hard: {cid}')
            else:
                require(all(isinstance(v, list) and len(v) == 5 and all(nonempty(a) for a in v) and len(set(v)) == 5 for v in rules.values()), f'five distinct anchors required: {cid}')
        cm = c.get('metrics', [])
        require(isinstance(cm, list) and all(isinstance(m, str) and m in metrics for m in cm) and len(set(cm)) == len(cm), f'invalid case metrics: {cid}')
        buckets[split].append(c)
    coverage = {split: {s: len({c['group'] for c in cases if stratum(c) == s}) for s in required} for split, cases in buckets.items()}
    require(all(n >= plan['min_groups_per_stratum'] for cov in coverage.values() for n in cov.values()), f'insufficient group coverage: {coverage}')
    if primary:
        require(all(any(primary in c.get('metrics', []) for c in buckets[s]) for s in ('validation', 'test')), 'primary metric needs validation and test coverage')
    return buckets, coverage


def freeze(plan_path, baseline, out):
    plan = load(plan_path)
    buckets, coverage = validate_plan(plan)
    # Freeze baseline and complete policy. Split bundles can be handed to distinct custodians.
    root = Path(out)
    root.mkdir(parents=True, exist_ok=False)
    manifest = {k: v for k, v in plan.items() if k != 'cases'}
    manifest.update(baseline_sha256=fingerprint(baseline), evaluator_sha256=evaluator_hash(), coverage=coverage,
                    splits={s: {'digest': digest(sorted(cases, key=lambda c: c['id'])), 'count': len(cases)} for s, cases in buckets.items()})
    for split, cases in buckets.items():
        folder = root / split
        folder.mkdir()
        exclusive(folder / 'cases.json', cases)
        exclusive(folder / 'manifest.json', manifest)
    exclusive(root / 'manifest.json', manifest)
    return manifest


def read_split(bundle, split):
    root = Path(bundle)
    m, cases = load(root / 'manifest.json'), load(root / 'cases.json')
    require(m.get('schema_version') == VERSION and split in SPLITS, 'invalid manifest/split')
    require(m.get('evaluator_sha256') == evaluator_hash(), 'evaluator changed; start a new experiment')
    require(len(cases) == m['splits'][split]['count'] and all(c['split'] == split for c in cases) and digest(sorted(cases, key=lambda c: c['id'])) == m['splits'][split]['digest'], 'frozen split changed')
    return m, cases


def ceiling(scores, min_delta, fraction):
    require(scores and all(number(s) and 0 <= s <= 1 for s in scores), 'invalid ceiling scores')
    exact = sum(s >= 1-EPS for s in scores) / len(scores)
    headroom = max(0, 1 - mean(scores))
    return {'max_fraction': exact, 'headroom': headroom, 'threshold_unreachable': headroom + EPS < min_delta,
            'saturated': exact + EPS >= fraction or headroom + EPS < min_delta}


def measure(run, case, manifest):
    result = {}
    for name in case.get('metrics', []):
        if name == 'output_chars':
            result[name] = len(run['output'])
            continue
        entry = run.get('measurements', {}).get(name)
        cfg = manifest['metrics'][name]
        require(isinstance(entry, dict) and number(entry.get('value')) and entry['value'] >= 0 and entry.get('unit') == cfg['unit'] and entry.get('protocol') == cfg['protocol'] and nonempty(entry.get('evidence')), f'missing/noncomparable {name}')
        result[name] = entry['value']
    return result


def evaluate(bundle, split, baseline, candidate, results):
    m, cases = read_split(bundle, split)
    bh, ch = fingerprint(baseline), fingerprint(candidate)
    require(bh == m['baseline_sha256'] and bh != ch, 'wrong baseline or unchanged candidate')
    data = load(results)
    require(data.get('manifest_digest') == digest(m) and data.get('split') == split, 'results mismatch')
    mode = data.get('mode')
    require(mode in ('pilot', 'independent'), 'invalid evaluation mode')
    if mode == 'independent':
        require(nonempty(data.get('custody_evidence')) and data.get('unseen_by_editor') is True, 'independent custody evidence required')
    byid = {c['id']: c for c in cases}
    n = m['repeats']
    expected = {(cid, v, r) for cid in byid for v in VARIANTS for r in range(1,n+1)}
    rows, sessions, judges = {}, set(), set()
    require(isinstance(data.get('runs'), list), 'runs required')
    for run in data['runs']:
        key = run['case_id'], run['variant'], run['repeat']
        require(type(key[2]) is int and key in expected and key not in rows, f'unexpected/duplicate run {key}')
        require(run.get('skill_sha256') == (bh if key[1] == 'baseline' else ch), 'run fingerprint mismatch')
        for field in ('environment', 'execution_session', 'judge_session', 'output'):
            require(nonempty(run.get(field)), f'missing {field}: {key}')
        require(run['environment'] == m['environment'], 'run environment differs from fixed plan')
        if mode == 'independent':
            require(run.get('blind_judge') is True and run['execution_session'] not in sessions and not run.get('reused_output', False), 'blindness/fresh execution required')
        sessions.add(run['execution_session']); judges.add(run['judge_session'])
        c = byid[key[0]]
        for kind in ('hard', 'soft'):
            scores = run.get(kind)
            require(isinstance(scores, dict) and set(scores) == set(c[kind]), f'incomplete {kind}: {key}')
            for entry in scores.values():
                require(isinstance(entry, dict) and nonempty(entry.get('evidence')), 'evidence required')
                require(type(entry.get('pass')) is bool if kind == 'hard' else type(entry.get('score')) is int and 0 <= entry['score'] <= 4, f'invalid {kind} score')
        scores = {k: x['score']/4 for k,x in run['soft'].items()}
        rows[key] = {'hard': all(x['pass'] for x in run['hard'].values()), 'scores': scores, 'soft': mean(scores.values()),
                     'metrics': measure(run, c, m), 'environment': run['environment']}
    require(set(rows) == expected, 'missing runs')
    if mode == 'independent':
        require(not sessions & judges, 'judge/execution context overlap')
    records, regressions, hard_fail, metric_regressions = [], [], [], []
    for cid,c in byid.items():
        rr = {v: [rows[cid,v,r] for r in range(1,n+1)] for v in VARIANTS}
        for b,a in zip(rr['baseline'], rr['candidate']):
            require(b['environment'] == a['environment'], 'comparison environment mismatch')
        rec = {'case_id': cid, 'stratum': stratum(c)}
        for v, items in rr.items():
            rec[v] = {'hard': mean(x['hard'] for x in items), 'soft': mean(x['soft'] for x in items),
                      'criteria': {k: mean(x['scores'][k] for x in items) for k in c['soft']},
                      'metrics': {k: mean(x['metrics'][k] for x in items) for k in c.get('metrics', [])}}
        if rec['candidate']['hard'] != 1: hard_fail.append(cid)
        for k,b in rec['baseline']['criteria'].items():
            if rec['candidate']['criteria'][k] + EPS < b: regressions.append(f'{cid}:{k}')
        rec['metric_gain'] = {}
        for k,b in rec['baseline']['metrics'].items():
            a = rec['candidate']['metrics'][k]
            rec['metric_gain'][k] = (b-a)/b if b > 0 else (0 if a == 0 else None)
            if a > b * (1+m['metrics'][k]['max_regression']) + EPS: metric_regressions.append(f'{cid}:{k}')
        records.append(rec)
    means = {v: {k: mean(c[v][k] for c in records) for k in ('hard','soft')} for v in VARIANTS}
    delta = means['candidate']['soft'] - means['baseline']['soft']
    primary = m['primary_metric']
    gains = [c['metric_gain'][primary] for c in records if primary in c['metric_gain']]
    # Average per-case relative gain; no cherry-picking, zero->positive is regression.
    gain = mean(gains) if gains and all(g is not None for g in gains) else None
    quality = delta + EPS >= m['min_quality_delta']
    efficient = gain is not None and gain + EPS >= m['min_efficiency_gain']
    ceiling_report = {}
    for s in ['all', *m['required_strata']]:
        subset = [c for c in records if s == 'all' or c['stratum'] == s]
        if subset:
            ceiling_report[s] = {v: ceiling([c[v]['soft'] for c in subset], m['min_quality_delta'], m['ceiling_fraction']) for v in VARIANTS}
            for v in VARIANTS:
                individual = [score for c in subset for k in c[v]['criteria'] for score in [c[v]['criteria'][k]]]
                ceiling_report[s][v]['criterion_max_fraction'] = sum(x >= 1-EPS for x in individual) / len(individual)
    reasons = []
    if hard_fail: reasons.append('Hard failure')
    if regressions: reasons.append('criterion-level mean quality regression')
    if metric_regressions: reasons.append('metric guard regression')
    if not (quality or efficient): reasons.append('neither quality nor efficiency threshold met')
    decision = ('rejected' if hard_fail or regressions or metric_regressions else
                ('needs_evaluator_review' if not (quality or efficient) and ceiling_report['all']['baseline']['saturated'] else 'rejected') if reasons else
                'pilot_candidate' if mode == 'pilot' else 'validation_pass' if split == 'validation' else 'review_candidate')
    return {'schema_version': VERSION, 'evaluation_id': m['evaluation_id'], 'evaluator_revision': m['evaluator_revision'],
            'manifest_digest': digest(m), 'evaluator_sha256': m['evaluator_sha256'], 'split': split, 'mode': mode, 'baseline_sha256': bh, 'candidate_sha256': ch,
            'results_sha256': sha(results), 'decision': decision, 'reasons': reasons, 'quality_gain': delta,
            'primary_metric': primary, 'efficiency_gain': gain, 'route': ('quality_and_efficiency' if quality and efficient else 'quality' if quality else 'efficiency' if efficient else None),
            'means': means, 'hard_failures': hard_fail, 'quality_regressions': regressions, 'metric_regressions': metric_regressions,
            'ceiling': ceiling_report, 'per_case': records, 'execution_sessions': sorted(sessions), 'judge_sessions': sorted(judges),
            'limitations': ['Semantic scores, measurement provenance and custody are supplied, not independently authenticated.', 'Pilot is not independent. Review required; no deployment.']}


def validate_test(bundle, baseline, candidate, validation_bundle, validation_results, validation_report):
    vr = evaluate(validation_bundle, 'validation', baseline, candidate, validation_results)
    require(vr == load(validation_report) and vr['decision'] == 'validation_pass', 'test requires recomputed independent validation pass')
    m, cases = read_split(bundle, 'test')
    require(vr['manifest_digest'] == digest(m), 'test manifest mismatch')
    return vr, m, cases


def release_test(bundle, baseline, candidate, validation_bundle, validation_results, validation_report, ledger):
    # Custodian runs before releasing prompts to a separate evaluator. No model calls here.
    vr,m,cases = validate_test(bundle, baseline, candidate, validation_bundle, validation_results, validation_report)
    root = Path(ledger); root.mkdir(parents=True, exist_ok=True)
    keys = {digest(['origin', c['origin_id']]) for c in cases} | {digest(['prompt', normalized(c['prompt'])]) for c in cases}
    claims = [root / ('case-' + key + '.json') for key in sorted(keys)]
    receipt = root / ('release-' + m['splits']['test']['digest'] + '.json')
    require(not receipt.exists() and not any(p.exists() for p in claims), 'test cases already released; new unseen cases required')
    rec = {'manifest_digest': digest(m), 'candidate_sha256': vr['candidate_sha256'], 'validation_report_sha256': sha(validation_report), 'test_digest': m['splits']['test']['digest'], 'case_claims': [p.name for p in claims]}
    # Atomic file creation; partial claim on interruption fails closed. Custody ledger must be shared and retained.
    for p in claims: exclusive(p, rec)
    exclusive(receipt, rec)
    return rec


def gate(bundle, split, baseline, candidate, results, validation_bundle=None, validation_results=None, validation_report=None, ledger=None):
    if split == 'validation':
        return evaluate(bundle, split, baseline, candidate, results)
    require(split == 'test' and all((validation_bundle, validation_results, validation_report, ledger)), 'test needs validation bundle, results, report and shared custody ledger')
    vr,m,cases = validate_test(bundle, baseline, candidate, validation_bundle, validation_results, validation_report)
    require(load(results).get('mode') == 'independent', 'test must be independent')
    root = Path(ledger); receipt = root / ('release-' + m['splits']['test']['digest'] + '.json')
    rec = load(receipt)
    require(rec['manifest_digest'] == digest(m) and rec['candidate_sha256'] == vr['candidate_sha256'] and rec['validation_report_sha256'] == sha(validation_report), 'test release receipt mismatch')
    keys = {digest(['origin', c['origin_id']]) for c in cases} | {digest(['prompt', normalized(c['prompt'])]) for c in cases}
    claims = ['case-' + key + '.json' for key in sorted(keys)]
    require(rec['case_claims'] == claims and all(load(root / f) == rec for f in claims), 'test custody claims missing or changed')
    exclusive(root / ('graded-' + m['splits']['test']['digest'] + '.json'), {'receipt_sha256': sha(receipt), 'results_sha256': sha(results)})
    tr = evaluate(bundle, 'test', baseline, candidate, results)
    require(not (set(tr['execution_sessions']) & (set(vr['execution_sessions']) | set(vr['judge_sessions']))) and not (set(tr['judge_sessions']) & set(vr['execution_sessions'])), 'validation/test context overlap')
    if tr['decision'] == 'review_candidate' and not (set(vr['route'].split('_and_')) & set(tr['route'].split('_and_'))):
        tr['decision'] = 'rejected'; tr['reasons'].append('validation improvement route did not generalize')
    tr['validation_report_sha256'] = sha(validation_report)
    tr['release_receipt_sha256'] = sha(receipt)
    return tr


def audit_legacy(results):
    d = load(results)
    require(d.get('mode') in ('pilot','independent'), 'legacy result mode required')
    report = {'schema_version': VERSION, 'source_sha256': sha(results), 'source_mode': d['mode'], 'reclassified': False, 'variants': {}}
    for v in VARIANTS:
        runs = [r for r in d['runs'] if r['variant'] == v]
        groups = {}
        for r in runs: groups.setdefault(r['case_id'], []).append(mean(x['score']/4 for x in r['soft'].values()))
        report['variants'][v] = {'ceiling': ceiling([mean(x) for x in groups.values()], .02, .8), 'mean_output_chars': mean(len(r['output']) for r in runs), 'runs': len(runs),
                                 'case_mean_chars': {cid: mean(len(r['output']) for r in runs if r['case_id'] == cid) for cid in groups},
                                 'run_max_fraction': sum(all(x['score'] == 4 for x in r['soft'].values()) for r in runs)/len(runs)}
    report['limitations'] = ['Retrospective diagnostics only. No new acceptance decision; legacy rubric had no frozen efficiency metric.']
    return report


def ingest(event_path, ledger):
    e = load(event_path)
    allowed = {'skill_id','skill_revision','target','kind','source_id','source_kind','observation','expected','evidence','hypothesis','generalized_prompt','ability','difficulty','group','consent','redacted','visibility'}
    require(isinstance(e, dict) and set(e) == allowed, 'event schema mismatch; no raw transcript fields')
    for k in allowed - {'consent','redacted'}: require(nonempty(e[k]), f'missing {k}')
    require(e['consent'] is True and e['redacted'] is True and e['visibility'] == 'local', 'explicit consent and local sanitized record required')
    require(e['target'] in ('skill','evaluator'), 'invalid improvement target')
    require(e['kind'] in ('success','failure','correction') and e['source_kind'] in ('observed','user_report','record') and e['difficulty'] in DIFFICULTIES, 'invalid event classification')
    root = Path(ledger); root.mkdir(parents=True, exist_ok=True)
    event_id = digest([e['skill_id'], e['source_id'], e['kind'], e['observation']])
    rec = {'schema_version': VERSION, 'event_id': event_id, 'source_sha256': sha(event_path), 'event': e,
           'proposal': {'split': 'train', 'origin_id': e['source_id'], 'group': e['group'], 'prompt': e['generalized_prompt'], 'ability': e['ability'], 'difficulty': e['difficulty'], 'status': 'needs_rubric_and_review'}}
    exclusive(root / (event_id + '.json'), rec)
    return rec


def qualify_event(event_id, ledger, review_path):
    """Turn a reviewed, generalized event into a complete Train case; never Test."""
    require(isinstance(event_id, str) and len(event_id) == 64 and all(c in '0123456789abcdef' for c in event_id), 'invalid event ID')
    root = Path(ledger); source = root / (event_id + '.json')
    event = load(source); decision = load(review_path)
    require(event.get('event_id') == event_id and event['proposal']['split'] == 'train', 'event mismatch')
    require(decision.get('decision') in ('promote','reject') and nonempty(decision.get('review_evidence')), 'review evidence and decision required')
    record = {'schema_version': VERSION, 'event_id': event_id, 'event_sha256': sha(source), 'review_sha256': sha(review_path), 'decision': decision['decision'], 'review_evidence': decision['review_evidence']}
    if decision['decision'] == 'promote':
        for kind in ('hard','soft'):
            rules = decision.get(kind)
            require(isinstance(rules,dict) and rules and all(nonempty(k) for k in rules), f'invalid {kind} rubric')
            if kind == 'hard': require(all(nonempty(v) for v in rules.values()), 'invalid Hard rubric')
            else: require(all(isinstance(v,list) and len(v)==5 and all(nonempty(a) for a in v) and len(set(v))==5 for v in rules.values()), 'five distinct Soft anchors required')
        cm=decision.get('metrics',[])
        require(isinstance(cm,list) and all(isinstance(k,str) and k in METRICS for k in cm) and len(set(cm))==len(cm), 'invalid metrics')
        require(nonempty(decision.get('case_id')), 'case_id required')
        case = {k:v for k,v in event['proposal'].items() if k != 'status'}
        case.update(id=decision['case_id'], hard=decision['hard'], soft=decision['soft'], metrics=cm)
        record['case'] = case
    dest=root/'reviews'; dest.mkdir(exist_ok=True)
    exclusive(dest/(event_id+'.json'),record)
    return record


def review(report_path, out, event_ledger=None):
    r = load(report_path)
    require(r.get('schema_version') == VERSION and 'ceiling' in r, 'v2 report required')
    saturated = [s for s,v in r['ceiling'].items() if v['baseline']['saturated'] or v['candidate']['saturated']]
    proposals = []
    if saturated: proposals.append({'target': 'evaluator', 'issue': 'ceiling', 'strata': saturated, 'action': 'Retain anchors; add harder independent cases and discrimination controls in new experiment.'})
    if r['mode'] == 'pilot': proposals.append({'target': 'evaluator', 'issue': 'independence', 'action': 'Obtain isolated fresh runs, blind judgments and separate test custody.'})
    if r['hard_failures'] or r['quality_regressions']: proposals.append({'target': 'skill', 'issue': 'regression', 'action': 'Reproduce on training cases; do not weaken rubric.'})
    if r['metric_regressions']: proposals.append({'target': 'skill', 'issue': 'efficiency guard', 'action': 'Reproduce and reduce resource regressions.'})
    if r['decision'] == 'rejected' and not proposals: proposals.append({'target': 'skill', 'issue': 'no measured improvement', 'action': 'Inspect training evidence or stop.'})
    if event_ledger:
        for path in sorted(Path(event_ledger).glob('*.json')):
            event = load(path)
            require(event.get('schema_version') == VERSION and event.get('proposal', {}).get('split') == 'train', 'invalid event ledger record')
            decision_path = Path(event_ledger) / 'reviews' / path.name
            if decision_path.exists():
                decision = load(decision_path)
                require(decision['event_id'] == event['event_id'] and decision['event_sha256'] == sha(path), 'event review mismatch')
                if decision['decision'] == 'reject': continue
                action = 'Use reviewed Train case in a new frozen plan; record reproduction.'
            else: action = 'Review generalized Train proposal and qualify with rubric before editing.'
            proposals.append({'target': event['event']['target'], 'issue': 'operational ' + event['event']['kind'], 'event_id': event['event_id'], 'action': action})
    result = {'schema_version': VERSION, 'source_sha256': sha(report_path), 'status': 'review_required', 'proposals': proposals, 'automatic_changes': False}
    exclusive(out, result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__); sub = p.add_subparsers(dest='cmd', required=True)
    for name, fields in [('freeze', ('plan','baseline','out')), ('gate', ('bundle','split','baseline','candidate','results','out')), ('audit-legacy', ('results','out')), ('ingest', ('event','ledger')), ('qualify-event', ('event-id','ledger','review')), ('review', ('report','out')), ('release-test', ('bundle','baseline','candidate','validation-bundle','validation-results','validation-report','ledger'))]:
        a = sub.add_parser(name)
        for field in fields: a.add_argument('--'+field, required=True)
        if name == 'review': a.add_argument('--event-ledger')
        if name == 'gate':
            for field in ('validation-bundle','validation-results','validation-report','ledger'): a.add_argument('--'+field)
    a = p.parse_args()
    try:
        if a.cmd == 'freeze': result = freeze(a.plan,a.baseline,a.out)
        elif a.cmd == 'gate':
            require(not Path(a.out).exists(), 'report already exists')
            result = gate(a.bundle,a.split,a.baseline,a.candidate,a.results,a.validation_bundle,a.validation_results,a.validation_report,a.ledger); exclusive(a.out,result)
        elif a.cmd == 'release-test': result = release_test(a.bundle,a.baseline,a.candidate,a.validation_bundle,a.validation_results,a.validation_report,a.ledger)
        elif a.cmd == 'audit-legacy': result = audit_legacy(a.results); exclusive(a.out,result)
        elif a.cmd == 'ingest': result = ingest(a.event,a.ledger)
        elif a.cmd == 'qualify-event': result = qualify_event(a.event_id,a.ledger,a.review)
        else: result = review(a.report,a.out,a.event_ledger)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)); return 0
    except (ValueError, TypeError, KeyError, OSError, AttributeError, ZeroDivisionError) as e:
        print(f'ERROR: {e}', file=sys.stderr); return 2


if __name__ == '__main__':
    sys.exit(main())
