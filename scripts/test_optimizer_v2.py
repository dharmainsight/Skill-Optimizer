#!/usr/bin/env python3
"""Synthetic known-outcome controls; no claim of LLM performance."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from optimizer import fingerprint, write, load
from optimizer_v2 import freeze, gate, release_test, digest, ceiling, ingest, qualify_event, review, audit_legacy, validate_plan


class V2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.b = self.root/'b'; self.c = self.root/'c'
        for folder, text in [(self.b,'baseline'),(self.c,'candidate')]:
            folder.mkdir(); (folder/'SKILL.md').write_text(text)
        self.p = {'schema_version':2,'evaluation_id':'synthetic-control','evaluator_revision':'v2-test', 'environment':'fixture', 'repeats':2,
                  'min_groups_per_stratum':1, 'min_quality_delta':.02,'min_efficiency_gain':.05,'ceiling_fraction':.8,
                  'primary_metric':'output_chars','metrics':{'output_chars':{'unit':'codepoints','protocol':'raw output','max_regression':0}},
                  'required_strata':['explain::basic','decide::advanced'], 'cases':[]}
        for split in ('train','validation','test'):
            for ab, dif in [('explain','basic'),('decide','advanced')]:
                cid=split+'-'+ab
                self.p['cases'].append({'id':cid,'group':cid,'origin_id':cid,'split':split,'ability':ab,'difficulty':dif,'prompt':'Synthetic '+cid,
                                       'hard':{'h':'required'},'soft':{'s':['0 absent','1 minor','2 partial','3 mostly','4 complete'],'t':['0 absent','1 minor','2 partial','3 mostly','4 complete']},'metrics':['output_chars']})
        self.pf=self.root/'plan.json'; write(self.pf,self.p); self.f=self.root/'frozen'; self.m=freeze(self.pf,self.b,self.f)
        self.vf=self.root/'validation-results.json'; self.tf=self.root/'test-results.json'; self.vr=self.root/'validation-report.json'; self.ledger=self.root/'custody'
    def data(self, split='validation', mode='pilot', b=2, c=3, length_b=100,length_c=100):
        return {'manifest_digest':digest(self.m),'split':split,'mode':mode,'custody_evidence':'synthetic fixture, not real session','unseen_by_editor':True,'runs':[
            {'case_id':case['id'],'variant':v,'repeat':r,'skill_sha256':fingerprint(self.b if v=='baseline' else self.c),
             'environment':'fixture','execution_session':f"{case['id']}-{v}-{r}",'judge_session':f'{split}-judge','blind_judge':mode=='independent',
             'output':'x'*(length_b if v=='baseline' else length_c),'hard':{'h':{'pass':True,'evidence':'fixture'}},
             'soft':{k:{'score':b if v=='baseline' else c,'evidence':'fixture'} for k in ('s','t')}}
            for case in self.p['cases'] if case['split']==split for v in ('baseline','candidate') for r in (1,2)]}
    def val(self,d):
        write(self.vf,d); return gate(self.f/'validation','validation',self.b,self.c,self.vf)
    def setup_test(self,route='quality'):
        d=self.data(mode='independent',b=4 if route=='efficiency' else 2,c=4 if route=='efficiency' else 3,length_c=80 if route=='efficiency' else 100)
        write(self.vr,self.val(d)); return release_test(self.f/'test',self.b,self.c,self.f/'validation',self.vf,self.vr,self.ledger)
    def run_test_gate(self,d):
        write(self.tf,d); return gate(self.f/'test','test',self.b,self.c,self.tf,self.f/'validation',self.vf,self.vr,self.ledger)
    def test_quality_pass(self): self.assertEqual(self.val(self.data())['route'],'quality')
    def test_equal_quality_efficiency_pass(self):
        r=self.val(self.data(b=4,c=4,length_c=80)); self.assertEqual(r['decision'],'pilot_candidate'); self.assertEqual(r['route'],'efficiency'); self.assertAlmostEqual(r['efficiency_gain'],.2)
    def test_both_routes(self): self.assertEqual(self.val(self.data(length_c=80))['route'],'quality_and_efficiency')
    def test_ceiling_review(self):
        r=self.val(self.data(b=4,c=4)); self.assertEqual(r['decision'],'needs_evaluator_review'); self.assertTrue(r['ceiling']['all']['baseline']['threshold_unreachable'])
    def test_near_ceiling(self): self.assertTrue(ceiling([.99,.99],.02,.8)['threshold_unreachable'])
    def test_unrelated_case_not_saturated(self): self.assertFalse(ceiling([.5,.75],.02,.8)['saturated'])
    def test_criterion_regression_hidden_by_mean(self):
        d=self.data(b=3,c=4,length_c=80)
        for x in d['runs']:
            if x['variant']=='candidate': x['soft']['s']['score']=2
        self.assertEqual(self.val(d)['decision'],'rejected')
    def test_hard_failure_blocks_shorter(self):
        d=self.data(b=4,c=4,length_c=80); next(x for x in d['runs'] if x['variant']=='candidate')['hard']['h']['pass']=False
        self.assertEqual(self.val(d)['decision'],'rejected')
    def test_resource_guard_blocks_quality(self): self.assertEqual(self.val(self.data(length_c=101))['decision'],'rejected')
    def test_missing_run(self):
        d=self.data();d['runs'].pop()
        with self.assertRaises(ValueError): self.val(d)
    def test_cross_split_group(self):
        p=copy.deepcopy(self.p);p['cases'][-1]['group']=p['cases'][0]['group']
        with self.assertRaises(ValueError):validate_plan(p)
    def test_cross_split_prompt(self):
        p=copy.deepcopy(self.p);p['cases'][-1]['prompt']='  '+p['cases'][0]['prompt'].upper()+' '
        with self.assertRaises(ValueError):validate_plan(p)
    def test_cross_split_origin(self):
        p=copy.deepcopy(self.p);p['cases'][-1]['origin_id']=p['cases'][0]['origin_id']
        with self.assertRaises(ValueError):validate_plan(p)
    def test_missing_stratum(self):
        p=copy.deepcopy(self.p);p['cases'].pop()
        with self.assertRaises(ValueError):validate_plan(p)
    def test_anchors(self):
        p=copy.deepcopy(self.p);p['cases'][0]['soft']['s']=['same']*5
        with self.assertRaises(ValueError):validate_plan(p)
    def test_split_tamper(self):
        path=self.f/'validation'/'cases.json';c=load(path);c[0]['prompt']='changed';write(path,c)
        with self.assertRaises(ValueError):self.val(self.data())
    def test_independence(self):
        d=self.data(mode='independent');d['runs'][1]['execution_session']=d['runs'][0]['execution_session']
        with self.assertRaises(ValueError):self.val(d)
    def test_reused_output(self):
        d=self.data(mode='independent');d['runs'][0]['reused_output']=True
        with self.assertRaises(ValueError):self.val(d)
    def test_no_custody(self):
        d=self.data(mode='independent');d['unseen_by_editor']=False
        with self.assertRaises(ValueError):self.val(d)
    def test_test_release_after_pilot_refused(self):
        write(self.vr,self.val(self.data()))
        with self.assertRaises(ValueError):release_test(self.f/'test',self.b,self.c,self.f/'validation',self.vf,self.vr,self.ledger)
    def test_test_without_release(self):
        write(self.vr,self.val(self.data(mode='independent')))
        with self.assertRaises(OSError):self.run_test_gate(self.data('test','independent'))
    def test_test_quality(self):
        self.setup_test();self.assertEqual(self.run_test_gate(self.data('test','independent'))['decision'],'review_candidate')
    def test_test_efficiency(self):
        self.setup_test('efficiency');self.assertEqual(self.run_test_gate(self.data('test','independent',b=4,c=4,length_c=80))['route'],'efficiency')
    def test_test_cannot_regrade(self):
        self.setup_test();d=self.data('test','independent');self.run_test_gate(d)
        with self.assertRaises(FileExistsError):self.run_test_gate(d)
    def test_test_cannot_release_twice(self):
        self.setup_test()
        with self.assertRaises(ValueError):release_test(self.f/'test',self.b,self.c,self.f/'validation',self.vf,self.vr,self.ledger)
    def test_forged_validation_report(self):
        r=self.val(self.data(mode='independent'));r['quality_gain']=999;write(self.vr,r)
        with self.assertRaises(ValueError):release_test(self.f/'test',self.b,self.c,self.f/'validation',self.vf,self.vr,self.ledger)
    def test_test_route_switch(self):
        self.setup_test();r=self.run_test_gate(self.data('test','independent',b=4,c=4,length_c=80));self.assertEqual(r['decision'],'rejected')
    def test_context_reuse_across_splits(self):
        self.setup_test();d=self.data('test','independent');d['runs'][0]['execution_session']=load(self.vf)['runs'][0]['execution_session']
        with self.assertRaises(ValueError):self.run_test_gate(d)
    def test_measurement_missing(self):
        p=copy.deepcopy(self.p);p['metrics']['wall_ms']={'unit':'ms','protocol':'same harness','max_regression':0};p['primary_metric']='wall_ms'
        for c in p['cases']:c['metrics'].append('wall_ms')
        pf=self.root/'p2';write(pf,p);self.f=self.root/'f2';self.m=freeze(pf,self.b,self.f)
        with self.assertRaises(ValueError):self.val(self.data())
    def test_measurement_protocol(self):
        p=copy.deepcopy(self.p);p['metrics']['wall_ms']={'unit':'ms','protocol':'same harness','max_regression':0};p['primary_metric']='wall_ms'
        for c in p['cases']:c['metrics'].append('wall_ms')
        pf=self.root/'p2';write(pf,p);self.f=self.root/'f2';self.m=freeze(pf,self.b,self.f)
        d=self.data(b=4,c=4)
        for r in d['runs']:r['measurements']={'wall_ms':{'value':100 if r['variant']=='baseline' else 80,'unit':'ms','protocol':'same harness','evidence':'synthetic fixture'}}
        self.assertEqual(self.val(d)['route'],'efficiency');d['runs'][0]['measurements']['wall_ms']['protocol']='different'
        with self.assertRaises(ValueError):self.val(d)
    def event(self):
        return dict(skill_id='synthetic',skill_revision='r1',target='skill',kind='correction',source_id='anonymous-1',source_kind='user_report',observation='a required condition was missing',expected='preserve it',evidence='generalized fixture',hypothesis='scope confusion',generalized_prompt='Synthetic new instruction',ability='explain',difficulty='basic',group='scope-family',consent=True,redacted=True,visibility='local')
    def test_event_and_review(self):
        p=self.root/'event';write(p,self.event());e=ingest(p,self.root/'events');self.assertEqual(e['proposal']['split'],'train')
        with self.assertRaises(FileExistsError):ingest(p,self.root/'events')
        r=self.val(self.data(b=4,c=4));write(self.vr,r);a=review(self.vr,self.root/'audit',self.root/'events');self.assertEqual({x['issue'] for x in a['proposals']},{'ceiling','independence','operational correction'})
    def test_qualify_event(self):
        p=self.root/'event';write(p,self.event());e=ingest(p,self.root/'events')
        q=self.root/'review';write(q,{'decision':'promote','review_evidence':'fixture review','case_id':'new-train','hard':{'h':'preserve condition'},'soft':{'s':['0 none','1 low','2 partial','3 mostly','4 complete']},'metrics':[]})
        record=qualify_event(e['event_id'],self.root/'events',q);self.assertEqual(record['case']['split'],'train');self.assertEqual(record['case']['origin_id'],'anonymous-1')
        with self.assertRaises(FileExistsError):qualify_event(e['event_id'],self.root/'events',q)
    def test_reject_event(self):
        p=self.root/'event';write(p,self.event());e=ingest(p,self.root/'events')
        q=self.root/'review';write(q,{'decision':'reject','review_evidence':'unsubstantiated fixture'})
        record=qualify_event(e['event_id'],self.root/'events',q);self.assertNotIn('case',record)
        r=self.val(self.data(b=4,c=4));write(self.vr,r);a=review(self.vr,self.root/'audit',self.root/'events');self.assertNotIn('operational correction',{x['issue'] for x in a['proposals']})
    def test_event_no_consent(self):
        p=self.root/'event';e=self.event();e['consent']=False;write(p,e)
        with self.assertRaises(ValueError):ingest(p,self.root/'events')
    def test_legacy_not_reclassified(self):
        p=self.root/'legacy';write(p,self.data(b=4,c=4,length_c=80));r=audit_legacy(p)
        self.assertFalse(r['reclassified']);self.assertEqual(r['variants']['baseline']['mean_output_chars'],100)

if __name__=='__main__':unittest.main(verbosity=2)
