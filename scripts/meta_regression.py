#!/usr/bin/env python3
"""Run common known-outcome synthetic controls through frozen v1 and v2."""
import argparse
import copy
import json
from pathlib import Path
import tempfile
import sys
import optimizer as old
import optimizer_v2 as new


def compare(controls):
    spec = old.load(controls)
    old.require(spec['schema_version'] == 1, 'unsupported control schema')
    old_hash = old.sha(Path(old.__file__))
    result = {'schema_version':1, 'control_sha256':old.sha(controls), 'v1_sha256':old_hash, 'v2_sha256':new.evaluator_hash(), 'mode':'synthetic_policy_bridge','controls':[]}
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); baseline=root/'baseline'; candidate=root/'candidate'
        for folder in (baseline,candidate): folder.mkdir(); (folder/'SKILL.md').write_text(folder.name)
        cases=[]
        for split in old.SPLITS:
            cases.append(dict(id=split,group=split,origin_id=split,split=split,ability='control',difficulty='basic',prompt='Synthetic '+split,hard={'h':'fixture required'},soft={k:['0 absent','1 minor','2 partial','3 mostly','4 complete'] for k in ('a','b')},metrics=['output_chars']))
        p2={'schema_version':2,'evaluation_id':'synthetic-meta','evaluator_revision':'v2','environment':'synthetic-fixture','repeats':2,'min_groups_per_stratum':1,'min_quality_delta':.02,'min_efficiency_gain':.05,'ceiling_fraction':.8,'primary_metric':'output_chars','metrics':{'output_chars':{'unit':'codepoints','protocol':'entire raw answer','max_regression':0}},'required_strata':['control::basic'],'cases':cases}
        p1={'repeats':2,'min_delta':.02,'cases':copy.deepcopy(cases)}
        for case in p1['cases']: case['soft']={k:'; '.join(v) for k,v in case['soft'].items()}
        old.write(root/'p1.json',p1);old.write(root/'p2.json',p2)
        m1=old.freeze(root/'p1.json',baseline,root/'v1');m2=new.freeze(root/'p2.json',baseline,root/'v2')
        for control in spec['controls']:
            runs=[]
            for idx,v in enumerate(old.VARIANTS):
                for rep in (1,2):
                    runs.append({'case_id':'validation','variant':v,'repeat':rep,'skill_sha256':old.fingerprint(baseline if v=='baseline' else candidate),'environment':'synthetic-fixture','execution_session':f'fixture-{v}-{rep}','judge_session':'fixture-judge','blind_judge':False,'output':'x'*control['chars'][idx],'hard':{'h':{'pass': True if v=='baseline' else control['hard'],'evidence':'synthetic label'}},'soft':{k:{'score':value,'evidence':'synthetic label'} for k,value in zip(('a','b'),control[v])}})
            old.write(root/'r1.json',{'mode':'pilot','manifest_sha256':m1['manifest_sha256'],'runs':runs});old.write(root/'r2.json',{'mode':'pilot','manifest_digest':new.digest(m2),'split':'validation','runs':runs})
            a=old.gate(root/'v1','validation',baseline,candidate,root/'r1.json'); b=new.gate(root/'v2'/'validation','validation',baseline,candidate,root/'r2.json')
            passed=a['decision']==control['v1'] and b['decision']==control['v2'] and b['route']==control['v2_route']
            result['controls'].append({'id':control['id'],'expected_v1':control['v1'],'actual_v1':a['decision'],'expected_v2':control['v2'],'actual_v2':b['decision'],'expected_route':control['v2_route'],'actual_route':b['route'],'pass':passed,'v1_soft_delta':a['soft_delta'],'v2_quality_gain':b['quality_gain'],'v2_efficiency_gain':b['efficiency_gain']})
    result['passed']=sum(c['pass'] for c in result['controls']);result['total']=len(result['controls']);result['decision']='provisional_controls_pass' if result['passed']==result['total'] else 'reject'
    result['limitations']=['Controls and candidate were developed in the same session. No independent holdout or measured LLM performance. No automatic approval.']
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',required=True);p.add_argument('--controls',default=str(Path(__file__).with_name('meta_controls.json')));a=p.parse_args()
    r=compare(a.controls);new.exclusive(a.out,r);print(json.dumps(r,ensure_ascii=False,indent=2));return 0 if r['decision']=='provisional_controls_pass' else 1

if __name__=='__main__':sys.exit(main())
