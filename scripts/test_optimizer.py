#!/usr/bin/env python3
"""Synthetic tests of gate behavior; not an LLM skill benchmark."""
import copy
import tempfile
import unittest
from pathlib import Path
from optimizer import freeze, gate, fingerprint, load, write


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.baseline = self.root / 'baseline'
        self.candidate = self.root / 'candidate'
        for folder, text in [(self.baseline, 'baseline'), (self.candidate, 'candidate')]:
            folder.mkdir(); (folder / 'SKILL.md').write_text(text, encoding='utf-8')
        self.plan = {'repeats': 2, 'cases': [{'id': name, 'group': name, 'split': split, 'prompt': 'synthetic input', 'hard': {'h': 'required'}, 'soft': {'s': '0..4 rubric'}} for name, split in [('tr','train'), ('va1','validation'), ('va2','validation'), ('te','test')]]}
        self.planfile = self.root / 'plan.json'; write(self.planfile, self.plan)
        self.frozen = self.root / 'frozen'
        self.manifest = freeze(self.planfile, self.baseline, self.frozen)
        self.results = self.root / 'results.json'

    def dataset(self, split='validation', mode='pilot'):
        return {'mode': mode, 'manifest_sha256': self.manifest['manifest_sha256'], 'runs': [
            {'case_id': c['id'], 'variant': v, 'repeat': r, 'skill_sha256': fingerprint(self.baseline if v == 'baseline' else self.candidate), 'environment': 'synthetic-model', 'execution_session': f"{c['id']}-{v}-{r}", 'judge_session': 'synthetic-judge', 'blind_judge': mode == 'independent', 'output': 'synthetic output', 'hard': {'h': {'pass': True, 'evidence': 'synthetic evidence'}}, 'soft': {'s': {'score': 2 if v == 'baseline' else 3, 'evidence': 'synthetic evidence'}}}
            for c in self.plan['cases'] if c['split'] == split for v in ('baseline','candidate') for r in (1,2)]}

    def evaluate(self, data, split='validation', report=None):
        write(self.results, data)
        return gate(self.frozen, split, self.baseline, self.candidate, self.results, report)

    def test_pilot(self):
        r = self.evaluate(self.dataset()); self.assertEqual(r['decision'], 'pilot_candidate'); self.assertAlmostEqual(r['soft_delta'], .25)

    def test_validation_and_test(self):
        r = self.evaluate(self.dataset(mode='independent')); self.assertEqual(r['decision'], 'validation_pass')
        report = self.root / 'validation.json'; write(report, r)
        r = self.evaluate(self.dataset('test','independent'), 'test', report); self.assertEqual(r['decision'], 'review_candidate')

    def test_hard_failure(self):
        d = self.dataset(); next(x for x in d['runs'] if x['variant']=='candidate')['hard']['h']['pass'] = False
        self.assertEqual(self.evaluate(d)['decision'], 'rejected')

    def test_regression(self):
        d = self.dataset()
        for x in d['runs']:
            if x['variant']=='candidate': x['soft']['s']['score'] = 1 if x['case_id']=='va1' else 4
        r=self.evaluate(d); self.assertGreater(r['soft_delta'],0); self.assertEqual(r['decision'],'rejected')

    def test_no_improvement(self):
        d = self.dataset()
        for x in d['runs']: x['soft']['s']['score']=2
        self.assertEqual(self.evaluate(d)['decision'],'rejected')

    def test_missing(self):
        d=self.dataset(); d['runs'].pop()
        with self.assertRaises(ValueError): self.evaluate(d)

    def test_duplicate(self):
        d=self.dataset(); d['runs'].append(copy.deepcopy(d['runs'][0]))
        with self.assertRaises(ValueError): self.evaluate(d)

    def test_evidence(self):
        d=self.dataset(); d['runs'][0]['soft']['s']['evidence']=''
        with self.assertRaises(ValueError): self.evaluate(d)

    def test_changed_cases(self):
        path=self.frozen/'validation.json'; c=load(path); c[0]['prompt']='changed'; write(path,c)
        with self.assertRaises(ValueError): self.evaluate(self.dataset())

    def test_wrong_version(self):
        d=self.dataset(); d['runs'][0]['skill_sha256']='wrong'
        with self.assertRaises(ValueError): self.evaluate(d)

    def test_group_leak(self):
        self.plan['cases'][1]['group']='tr'; write(self.planfile,self.plan)
        with self.assertRaises(ValueError): freeze(self.planfile,self.baseline,self.root/'other')

    def test_context_reuse(self):
        d=self.dataset(mode='independent'); d['runs'][1]['execution_session']=d['runs'][0]['execution_session']
        with self.assertRaises(ValueError): self.evaluate(d)

    def test_environment_mismatch(self):
        d=self.dataset(); d['runs'][0]['environment']='other'
        with self.assertRaises(ValueError): self.evaluate(d)

    def test_test_without_validation(self):
        with self.assertRaises(ValueError): self.evaluate(self.dataset('test','independent'),'test')


if __name__ == '__main__':
    unittest.main(verbosity=2)
