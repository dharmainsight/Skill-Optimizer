import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from session_state import checkpoint, history, resume, prioritize, consolidate, rollback, digest, registry


class SessionStateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/'registry.json').write_text(json.dumps({'schema_version':1,'skills':[{'id':'wakarimi','repository':'owner/repo','branch':'main','status':'active'},{'id':'other','repository':None,'branch':None,'status':'unregistered'}]}))
        self.x={'schema_version':1,'skill_id':'wakarimi','run_id':'run1','previous':None,'optimizer_commit':'a'*40,'target_commit':'b'*40,'evaluation_id':None,'stage':'observed','mode':'not_run','decision':'pending','next_action':'Freeze plan','artifacts':[],'tasks':[],'public_reviewed':True}

    def save(self,x):
        p=self.root/'input.json'; p.write_text(json.dumps(x)); return checkpoint(self.root,p)

    def advance(self,**kwargs):
        self.x=copy.deepcopy(self.x); self.x['previous']=digest(self.x); self.x.update(kwargs); return self.save(self.x)

    def art(self,kind,storage='restricted',content=b'data'):
        return {'id':kind,'kind':kind,'storage':storage,'locator':'opaque-1' if storage!='public_git' else 'owner/repo@'+'a'*40+':data.json','sha256':hashlib.sha256(content).hexdigest()}

    def test_discover(self): self.assertEqual(registry(self.root)['other']['status'],'unregistered')
    def test_new_run(self): self.assertEqual(resume(self.root,'wakarimi')['status'],'new_run')
    def test_unregistered(self):
        with self.assertRaises(ValueError): resume(self.root,'other')
    def test_save_resume(self):
        c=self.save(self.x); self.assertEqual(resume(self.root,'wakarimi')['checkpoint_id'],c['checkpoint_id']); self.assertEqual(len(history(self.root,'wakarimi')),1)
    def test_missing_artifacts(self):
        self.save(self.x); self.advance(stage='planned',evaluation_id='ev1',artifacts=[self.art('plan')]); self.assertEqual(resume(self.root,'wakarimi')['status'],'blocked_artifacts')
    def test_verified_artifacts(self):
        self.save(self.x); self.advance(stage='planned',evaluation_id='ev1',artifacts=[self.art('plan')]); (self.root/'plan').write_bytes(b'data'); self.assertEqual(resume(self.root,'wakarimi',self.root)['status'],'ready_to_resume'); (self.root/'plan').write_bytes(b'bad'); self.assertEqual(resume(self.root,'wakarimi',self.root)['status'],'blocked_artifacts')
    def test_ephemeral_recovery(self):
        self.save(self.x); self.advance(stage='planned',evaluation_id='ev1',artifacts=[self.art('plan','ephemeral')]); (self.root/'plan').write_bytes(b'data'); self.assertEqual(resume(self.root,'wakarimi',self.root)['status'],'ready_to_resume')
    def test_role_separation(self):
        self.save(self.x); self.advance(stage='planned',evaluation_id='ev1',artifacts=[self.art('plan'),self.art('test_bundle')]); (self.root/'plan').write_bytes(b'data'); r=resume(self.root,'wakarimi',self.root); self.assertEqual(r['status'],'ready_to_resume'); self.assertEqual(r['withheld'],['test_bundle']); self.assertNotIn('test_bundle',[a['id'] for a in r['checkpoint']['artifacts']]); self.assertEqual(resume(self.root,'wakarimi',self.root,'custodian')['status'],'blocked_artifacts')
    def test_stale(self):
        self.save(self.x)
        with self.assertRaises(ValueError): self.save(self.x)
    def test_pin(self):
        self.save(self.x)
        with self.assertRaises(ValueError): self.advance(optimizer_commit='c'*40)
    def test_skip(self):
        self.save(self.x)
        with self.assertRaises(ValueError): self.advance(stage='edited',evaluation_id='ev1',artifacts=[self.art('plan'),self.art('candidate')])
    def test_review(self):
        self.x['public_reviewed']=False
        with self.assertRaises(ValueError): self.save(self.x)
    def test_public_test(self):
        self.x['artifacts']=[self.art('test','public_git')]
        with self.assertRaises(ValueError): self.save(self.x)
    def test_mutation(self):
        self.save(self.x); self.advance(stage='planned',evaluation_id='ev1',artifacts=[self.art('plan')]);
        with self.assertRaises(ValueError): self.advance(artifacts=[])
    def test_fork(self):
        self.save(self.x); old=copy.deepcopy(self.x); self.advance(next_action='First'); old.update(previous=digest(old),next_action='Second'); (self.root/'state'/'wakarimi'/(digest(old)+'.json')).write_text(json.dumps(old))
        with self.assertRaises(ValueError): history(self.root,'wakarimi')
    def test_early_close_and_new_run(self):
        self.save(self.x); self.advance(stage='closed',decision='abandoned',artifacts=[self.art('decision')]); self.advance(stage='observed',run_id='run2',decision='pending',artifacts=[],target_commit='c'*40); self.assertEqual(len(history(self.root,'wakarimi')),3)
    def test_pilot_cannot_approve(self):
        self.save(self.x)
        with self.assertRaises(ValueError): self.advance(stage='closed',evaluation_id='ev1',mode='pilot',decision='approved',artifacts=[self.art(k) for k in ('plan','candidate','validation','test','decision','test_ledger')])
    def test_priority_and_pending(self):
        def t(id,severity): return {'id':id,'severity':severity,'evidence':'hypothesis','status':'open','summary':'Public task','source_id':'s1'}
        self.x['tasks']=[t('a','maintenance'),t('b','safety')]; self.save(self.x); self.assertEqual([x['id'] for x in prioritize(self.root,'wakarimi')],['b','a'])
        with self.assertRaises(ValueError): self.advance(tasks=[])
    def test_rollback(self):
        self.save(self.x); self.assertEqual(rollback(self.root,'wakarimi','b'*40,'incident1')['status'],'proposal_only')
        with self.assertRaises(ValueError): rollback(self.root,'wakarimi','z'*40,'incident1')
    def test_consolidate(self):
        ledger=self.root/'ledger'; ledger.mkdir(); event={'skill_id':'wakarimi','source_id':'s1','kind':'success','observation':'PRIVATE'}; eid=digest(['wakarimi','s1','success','PRIVATE']); row={'schema_version':2,'event_id':eid,'event':event,'proposal':{'split':'train'}}; p=ledger/(eid+'.json'); p.write_text(json.dumps(row)); report=consolidate([ledger,ledger],'wakarimi'); self.assertEqual(len(report['events']),1); self.assertNotIn('PRIVATE',json.dumps(report)); self.assertEqual(report['events'][0]['status'],'unreviewed')
        (ledger/'reviews').mkdir(); (ledger/'reviews'/p.name).write_text(json.dumps({'event_id':eid,'event_sha256':'wrong','decision':'promote','case':{'split':'train'}}))
        with self.assertRaises(ValueError): consolidate([ledger],'wakarimi')

if __name__=='__main__': unittest.main()
