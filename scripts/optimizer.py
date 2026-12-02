#!/usr/bin/env python3
"""Freeze evaluation cases and compare recorded runs. No model calls or deployment."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

SPLITS = ('train', 'validation', 'test')
VARIANTS = ('baseline', 'candidate')
EPS = 1e-12


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def nonempty(s):
    return isinstance(s, str) and bool(s.strip())


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def fingerprint(folder):
    root = Path(folder)
    require(root.is_dir() and (root / 'SKILL.md').is_file(), 'complete skill folder with SKILL.md required')
    require(not root.is_symlink(), 'symlink root not supported')
    entries = []
    for p in sorted(root.rglob('*')):
        require(not p.is_symlink(), f'symlink not supported: {p}')
        if p.is_file():
            entries.append([p.relative_to(root).as_posix(), sha(p)])
    return hashlib.sha256(json.dumps(entries, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def freeze(plan_path, baseline, out):
    plan = load(plan_path)
    require(isinstance(plan, dict), 'plan must be an object')
    repeats = plan.get('repeats', 3)
    delta = plan.get('min_delta', 0.02)
    weight = plan.get('soft_weight', 0.5)
    require(type(repeats) is int and repeats >= 2, 'repeats must be integer >= 2')
    require(number(delta) and 0 < delta <= 1, 'min_delta must be in (0, 1]')
    require(number(weight) and 0 <= weight <= 1, 'soft_weight must be in [0, 1]')
    require(isinstance(plan.get('cases'), list), 'cases must be a list')
    ids, groups = set(), {}
    buckets = {s: [] for s in SPLITS}
    for case in plan['cases']:
        require(isinstance(case, dict), 'invalid case')
        for key in ('id', 'group', 'split', 'prompt'):
            require(nonempty(case.get(key)), f'case missing {key}')
        cid, group, split = case['id'], case['group'], case['split']
        require(cid not in ids, f'duplicate case id: {cid}')
        require(split in SPLITS, f'invalid split: {split}')
        require(groups.get(group, split) == split, f'group crosses splits: {group}')
        ids.add(cid)
        groups[group] = split
        for kind in ('hard', 'soft'):
            rules = case.get(kind)
            require(isinstance(rules, dict) and rules and all(nonempty(k) and nonempty(v) for k, v in rules.items()), f'{cid}: invalid {kind} rubric')
        buckets[split].append(case)
    require(all(buckets.values()), 'train, validation and test must each contain at least one case')
    baseline_hash = fingerprint(baseline)
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=False)
    manifest = {'schema_version': 1, 'baseline_sha256': baseline_hash, 'repeats': repeats, 'min_delta': delta, 'soft_weight': weight, 'splits': {}}
    for split, cases in buckets.items():
        path = dest / f'{split}.json'
        write(path, cases)
        manifest['splits'][split] = {'sha256': sha(path), 'count': len(cases)}
    write(dest / 'manifest.json', manifest)
    return {'manifest_sha256': sha(dest / 'manifest.json'), **manifest}


def gate(frozen, split, baseline, candidate, results, validation_report=None):
    root = Path(frozen)
    manifest_path = root / 'manifest.json'
    manifest = load(manifest_path)
    manifest_hash = sha(manifest_path)
    require(manifest.get('schema_version') == 1, 'unsupported manifest schema')
    bh, ch = fingerprint(baseline), fingerprint(candidate)
    require(bh == manifest['baseline_sha256'], 'baseline differs from frozen version')
    require(bh != ch, 'candidate is unchanged')
    cases_path = root / f'{split}.json'
    require(sha(cases_path) == manifest['splits'][split]['sha256'], 'frozen cases changed')
    cases = load(cases_path)
    require(len(cases) == manifest['splits'][split]['count'], 'case count changed')
    if split == 'test':
        require(validation_report is not None, 'test requires validation report')
        vr = load(validation_report)
        require(vr.get('decision') == 'validation_pass' and vr.get('split') == 'validation' and vr.get('manifest_sha256') == manifest_hash and vr.get('baseline_sha256') == bh and vr.get('candidate_sha256') == ch, 'test requires validation_pass for same plan and versions')
    data = load(results)
    require(data.get('manifest_sha256') == manifest_hash, 'results do not match frozen manifest')
    mode = data.get('mode')
    require(mode in ('pilot', 'independent'), 'mode must be pilot or independent')
    case_map = {c['id']: c for c in cases}
    repeats = manifest['repeats']
    expected = {(c, v, r) for c in case_map for v in VARIANTS for r in range(1, repeats+1)}
    seen, sessions, judge_sessions, rows = set(), set(), set(), {}
    require(isinstance(data.get('runs'), list), 'runs must be a list')
    for run in data['runs']:
        require(isinstance(run, dict), 'invalid run')
        cid, variant, r = run.get('case_id'), run.get('variant'), run.get('repeat')
        require(nonempty(cid) and nonempty(variant) and type(r) is int, 'invalid run identity')
        key = cid, variant, r
        require(key in expected and key not in seen, f'unexpected or duplicate run: {key}')
        seen.add(key)
        require(run.get('skill_sha256') == (bh if variant == 'baseline' else ch), f'{key}: incorrect skill fingerprint')
        for field in ('environment', 'execution_session', 'judge_session', 'output'):
            require(nonempty(run.get(field)), f'{key}: missing {field}')
        if mode == 'independent':
            require(run.get('blind_judge') is True, f'{key}: blind judge not declared')
            require(run['execution_session'] not in sessions, f'{key}: execution context reused')
        sessions.add(run['execution_session'])
        judge_sessions.add(run['judge_session'])
        case = case_map[cid]
        for kind in ('hard', 'soft'):
            scores = run.get(kind)
            require(isinstance(scores, dict) and set(scores) == set(case[kind]), f'{key}: incomplete or unexpected {kind} scores')
            for criterion, entry in scores.items():
                require(isinstance(entry, dict) and nonempty(entry.get('evidence')), f'{key}: missing evidence for {criterion}')
                if kind == 'hard':
                    require(type(entry.get('pass')) is bool, f'{key}: Hard must be boolean')
                else:
                    score = entry.get('score')
                    require(type(score) is int and 0 <= score <= 4, f'{key}: Soft must be integer 0..4')
        hard = int(all(x['pass'] for x in run['hard'].values()))
        soft = sum(x['score'] for x in run['soft'].values()) / (4 * len(run['soft']))
        rows[key] = {'hard': hard, 'soft': soft, 'environment': run['environment']}
    require(seen == expected, f'missing runs: {sorted(expected-seen)}')
    if mode == 'independent':
        require(not (sessions & judge_sessions), 'judge must be separate from all execution sessions')
    for cid in case_map:
        for r in range(1, repeats+1):
            require(rows[cid,'baseline',r]['environment'] == rows[cid,'candidate',r]['environment'], f'{cid}/{r}: comparison environment differs')
    per_case = []
    for cid in case_map:
        record = {'case_id': cid}
        for v in VARIANTS:
            rr = [rows[cid,v,r] for r in range(1, repeats+1)]
            record[v] = {k: sum(x[k] for x in rr) / repeats for k in ('hard','soft')}
        record['soft_delta'] = record['candidate']['soft'] - record['baseline']['soft']
        per_case.append(record)
    means = {}
    for v in VARIANTS:
        means[v] = {k: sum(c[v][k] for c in per_case) / len(per_case) for k in ('hard','soft')}
        w = manifest['soft_weight']
        means[v]['weighted_reference'] = (1-w)*means[v]['hard'] + w*means[v]['soft']
    delta = means['candidate']['soft'] - means['baseline']['soft']
    hard_fail = [c['case_id'] for c in per_case if c['candidate']['hard'] != 1]
    regressions = [c['case_id'] for c in per_case if c['soft_delta'] < -EPS]
    reasons = []
    if hard_fail:
        reasons.append('candidate failed one or more Hard conditions')
    if regressions:
        reasons.append('case-level mean Soft regression')
    if delta + EPS < manifest['min_delta']:
        reasons.append('overall Soft improvement below threshold')
    if reasons:
        decision = 'rejected'
    elif mode == 'pilot':
        decision = 'pilot_candidate'
    else:
        decision = 'validation_pass' if split == 'validation' else 'review_candidate'
    return {'schema_version': 1, 'decision': decision, 'split': split, 'mode': mode,
            'manifest_sha256': manifest_hash, 'baseline_sha256': bh, 'candidate_sha256': ch,
            'results_sha256': sha(results), 'validation_report_sha256': sha(validation_report) if split == 'test' else None,
            'cases': len(cases), 'repeats_per_variant': repeats, 'runs': len(rows), 'means': means,
            'soft_delta': delta, 'min_delta': manifest['min_delta'], 'hard_failures': hard_fail,
            'soft_regressions': regressions, 'reasons': reasons, 'per_case': per_case,
            'limitations': ['Scores and execution independence are supplied by the evaluator, not independently verified by this script.', 'No automatic deployment; review required.']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    f = sub.add_parser('fingerprint'); f.add_argument('folder')
    f = sub.add_parser('freeze')
    for a in ('plan', 'baseline', 'out'): f.add_argument('--'+a, required=True)
    g = sub.add_parser('gate')
    for a in ('frozen','baseline','candidate','results','out'): g.add_argument('--'+a, required=True)
    g.add_argument('--split', choices=('validation','test'), required=True)
    g.add_argument('--validation-report')
    args = p.parse_args()
    try:
        if args.command == 'fingerprint':
            print(fingerprint(args.folder))
        elif args.command == 'freeze':
            print(json.dumps(freeze(args.plan, args.baseline, args.out), ensure_ascii=False, indent=2))
        else:
            require(not Path(args.out).exists(), 'report already exists; use a new filename')
            result = gate(args.frozen, args.split, args.baseline, args.candidate, args.results, args.validation_report)
            write(args.out, result)
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, TypeError, KeyError, OSError, AttributeError) as e:
        print(f'ERROR: {e}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
