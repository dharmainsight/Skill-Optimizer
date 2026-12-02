#!/usr/bin/env python3
"""Portable checkpoint journal. No network calls, raw data uploads, or git writes."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from optimizer_v2 import canonical, digest

STAGES = ('observed', 'planned', 'edited', 'validated', 'tested', 'closed')
REQUIRED = (set(), {'plan'}, {'plan','candidate'}, {'plan','candidate','validation'},
            {'plan','candidate','validation','test'}, set())
KINDS = {'plan','candidate','validation','test','baseline','event_index','decision','diff','test_ledger','report','sealed_plan','validation_bundle','test_bundle'}
RESTRICTED_KINDS = {'sealed_plan','validation_bundle','test_bundle','test','test_ledger'}
ROLE_HIDDEN = {'editor': RESTRICTED_KINDS, 'validator': {'sealed_plan','test_bundle','test','test_ledger'}, 'custodian': set()}
DECISIONS = {'pending','pilot_candidate','rejected','review_required','approved','abandoned'}
SEVERITIES = ('safety','quality','efficiency','maintenance')
EVIDENCE = ('verified','user_report','hypothesis')
FIELDS = {'schema_version','skill_id','run_id','previous','optimizer_commit','target_commit',
          'evaluation_id','stage','mode','decision','next_action','artifacts','tasks','public_reviewed'}


def need(ok, msg):
    if not ok: raise ValueError(msg)


def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))


def ident(s):
    return isinstance(s,str) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}',s) is not None


def hexid(s,n):
    return isinstance(s,str) and re.fullmatch(r'[0-9a-f]{'+str(n)+r'}',s) is not None


def short(s):
    return isinstance(s,str) and 0 < len(s) <= 240 and '\n' not in s and '\r' not in s


def registry(root):
    data=read(Path(root)/'registry.json')
    need(data.get('schema_version')==1 and isinstance(data.get('skills'),list),'invalid registry')
    out={}
    for x in data['skills']:
        need(set(x)=={'id','repository','branch','status'} and ident(x['id']) and x['id'] not in out,'invalid registry entry')
        need(x['status'] in ('active','unregistered'),'invalid status')
        if x['status']=='active':
            need(isinstance(x['repository'],str) and re.fullmatch(r'[\w.-]+/[\w.-]+',x['repository']) and ident(x['branch']),'invalid source')
        else: need(x['repository'] is None and x['branch'] is None,'unregistered source must be empty')
        out[x['id']]=x
    return out


def active(root,skill):
    r=registry(root); need(skill in r and r[skill]['status']=='active','skill not registered/active'); return r[skill]


def validate(x):
    need(isinstance(x,dict) and set(x)==FIELDS and x['schema_version']==1,'invalid checkpoint schema')
    need(x['public_reviewed'] is True,'public metadata review required')
    need(ident(x['skill_id']) and ident(x['run_id']),'invalid identifiers')
    need(x['previous'] is None or hexid(x['previous'],64),'invalid parent')
    need(all(hexid(x[k],40) for k in ('optimizer_commit','target_commit')),'pin both Git commits')
    need(x['stage'] in STAGES and x['mode'] in ('pilot','independent','not_run') and x['decision'] in DECISIONS,'invalid state')
    need(x['evaluation_id'] is None or ident(x['evaluation_id']),'invalid evaluation ID')
    need(x['stage']=='observed' or x['evaluation_id'] is not None or (x['stage']=='closed' and x['decision']=='abandoned'),'evaluation ID required')
    need(short(x['next_action']),'public next action required')
    need(isinstance(x['artifacts'],list) and isinstance(x['tasks'],list),'invalid collections')
    ids=set(); kinds=set()
    for a in x['artifacts']:
        need(set(a)=={'id','kind','sha256','storage','locator'} and ident(a['id']) and a['id'] not in ids and a['kind'] in KINDS and hexid(a['sha256'],64),'invalid artifact')
        # Restricted locators are opaque IDs, never private URLs, paths or credentials.
        need(a['storage'] in ('public_git','restricted','ephemeral'),'invalid storage')
        if a['storage']=='public_git':
            need(isinstance(a['locator'],str) and re.fullmatch(r'[\w.-]+/[\w.-]+@[0-9a-f]{40}:[\w./-]+',a['locator']) and '..' not in a['locator'] and '//' not in a['locator'],'use pinned public Git locator')
            need(a['kind'] not in RESTRICTED_KINDS,'test material must be restricted')
        else: need(ident(a['locator']),'use opaque storage ID')
        ids.add(a['id']); kinds.add(a['kind'])
    need(REQUIRED[STAGES.index(x['stage'])] <= kinds,'missing stage artifacts')
    if x['stage']=='closed':
        need(x['decision']!='pending' and 'decision' in kinds,'closed state needs decision evidence')
    else: need(x['decision']=='pending','decisions belong to closed state')
    if x['decision']=='approved':
        need(x['mode']=='independent' and {'plan','candidate','validation','test','decision','test_ledger'}<=kinds,'approval requires recorded independent test and decision')
        need(not any(a['storage']=='ephemeral' for a in x['artifacts']),'approval evidence must be durable')
    taskids=set()
    for t in x['tasks']:
        need(set(t)=={'id','severity','evidence','status','summary','source_id'} and ident(t['id']) and t['id'] not in taskids,'invalid task')
        need(t['severity'] in SEVERITIES and t['evidence'] in EVIDENCE and t['status'] in ('open','done','blocked') and short(t['summary']) and ident(t['source_id']),'invalid task fields')
        taskids.add(t['id'])
    return x


def transition(old,new):
    if old is None:
        need(new['previous'] is None and new['stage']=='observed','first checkpoint must be observed'); return
    need(new['previous']==digest(old) and new['skill_id']==old['skill_id'],'stale or foreign parent')
    new_tasks={t['id']:t for t in new['tasks']}
    need(all(t['status']=='done' or (t['id'] in new_tasks and new_tasks[t['id']]['source_id']==t['source_id']) for t in old['tasks']),'unresolved task removed or source changed')
    if new['run_id']!=old['run_id']:
        need(old['stage']=='closed' and new['stage']=='observed','close previous run first'); return
    need(old['stage']!='closed','closed run is immutable')
    need(all(old[k]==new[k] for k in ('optimizer_commit','target_commit')),'commits changed mid-run')
    need(old['evaluation_id'] is None or old['evaluation_id']==new['evaluation_id'],'evaluation changed mid-run')
    need(old['mode']=='not_run' or old['mode']==new['mode'],'evaluation mode changed mid-run')
    a,b=map(STAGES.index,(old['stage'],new['stage']))
    need(b==a or b==a+1 or (new['stage']=='closed' and new['decision']!='approved'),'invalid stage transition')
    if new['decision']=='approved': need(old['stage']=='tested' and old['mode']=='independent','approval requires tested checkpoint')
    old_refs={a['id']:a for a in old['artifacts']}; new_refs={a['id']:a for a in new['artifacts']}
    need(all(new_refs.get(k)==v for k,v in old_refs.items()),'artifact history removed or changed; add a new ID')


def history(root,skill):
    active(root,skill); records={}; children={}
    for p in sorted((Path(root)/'state'/skill).glob('*.json')):
        x=validate(read(p)); key=digest(x)
        need(x['skill_id']==skill and p.name==key+'.json','journal content/path mismatch')
        need(x['previous'] not in children,'checkpoint fork; reconcile manually')
        children[x['previous']]=key; records[key]=x
    chain=[]; parent=None; seen=set(); runs=set()
    while parent in children:
        key=children[parent]; need(key not in seen,'cycle in journal'); seen.add(key)
        x=records[key]; old=chain[-1] if chain else None; transition(old,x)
        if old is None or old['run_id']!=x['run_id']:
            need(x['run_id'] not in runs,'run ID reused'); runs.add(x['run_id'])
        chain.append(x); parent=key
    need(len(seen)==len(records),'orphan checkpoint'); return chain


def checkpoint(root,path):
    x=validate(read(path)); chain=history(root,x['skill_id']); old=chain[-1] if chain else None
    transition(old,x)
    if old is not None and old['run_id']!=x['run_id']:
        need(x['run_id'] not in {r['run_id'] for r in chain},'run ID reused')
    dest=Path(root)/'state'/x['skill_id']/(digest(x)+'.json'); dest.parent.mkdir(parents=True,exist_ok=True)
    # Git publication must additionally compare-and-swap remote HEAD; local concurrent writers are unsupported.
    with dest.open('x',encoding='utf-8') as f: f.write(canonical(x).decode()+'\n')
    return {'checkpoint_id':digest(x),'path':str(dest),'publication':'pending remote verification'}


def resume(root,skill,artifact_dir=None,role='editor'):
    need(role in ROLE_HIDDEN,'invalid role')
    chain=history(root,skill); entry=active(root,skill)
    if not chain: return {'skill':entry,'status':'new_run','checkpoint_id':None,'next_action':'Resolve current approved Git commits; create observed checkpoint.'}
    x=chain[-1]; verified=[]; missing=[]; hidden=[]
    for a in x['artifacts']:
        if a['kind'] in ROLE_HIDDEN[role]:
            hidden.append(a['id']); continue
        # Artifact bytes must be retrieved by an authorized operator, named by artifact ID, and verified locally.
        p=Path(artifact_dir)/a['id'] if artifact_dir else None
        if p is not None and p.is_file() and not p.is_symlink() and hashlib.sha256(p.read_bytes()).hexdigest()==a['sha256']: verified.append(a['id'])
        else: missing.append(a['id'])
    return {'skill':entry,'checkpoint_id':digest(x),'checkpoint':dict(x,artifacts=[a for a in x['artifacts'] if a['id'] not in hidden]),'verified':verified,'unverified':missing,'withheld':hidden,'role':role,
            'status':'closed' if x['stage']=='closed' else ('blocked_artifacts' if missing else 'ready_to_resume'),
            'next_action':x['next_action'],'requires_remote_commit_and_access_check':True}


def prioritize(root,skill):
    chain=history(root,skill); tasks=chain[-1]['tasks'] if chain else []
    return sorted((t for t in tasks if t['status']!='done'),key=lambda t:(SEVERITIES.index(t['severity']),EVIDENCE.index(t['evidence']),t['id']))


def consolidate(ledgers,skill):
    """Index reviewed v2 Train cases by digest; never emit prompts, outputs or private paths."""
    events={}
    for root in map(Path,ledgers):
        for p in sorted(root.glob('*.json')):
            x=read(p); eid=x.get('event_id'); need(hexid(eid,64) and p.stem==eid,'invalid event ID')
            if x.get('event',{}).get('skill_id')!=skill: continue
            need(x.get('schema_version')==2 and x.get('proposal',{}).get('split')=='train','invalid event')
            need(eid==digest([skill,x['event']['source_id'],x['event']['kind'],x['event']['observation']]),'event identity mismatch')
            review=root/'reviews'/p.name; item={'event_id':eid,'event_digest':digest(x),'status':'unreviewed','review_digest':None}
            if review.exists():
                r=read(review); need(r.get('event_id')==eid and r.get('event_sha256')==hashlib.sha256(p.read_bytes()).hexdigest() and r.get('decision') in ('promote','reject'),'review mismatch')
                if r['decision']=='promote': need(r.get('case',{}).get('split')=='train','only Train may be promoted')
                item.update(status=r['decision'],review_digest=digest(r))
            if eid in events:
                old=events[eid]; need(old['event_digest']==item['event_digest'],'conflicting event records')
                if old['status']=='unreviewed': events[eid]=item
                elif item['status']!='unreviewed': need(old==item,'conflicting review records')
            else: events[eid]=item
    return {'skill_id':skill,'events':sorted(events.values(),key=lambda x:x['event_id']),'public_safe':False,'action':'Review before publishing nonconfidential aggregate; retrieve original reviewed Train cases separately.'}


def rollback(root,skill,known_good,reason):
    chain=history(root,skill); need(chain and hexid(known_good,40) and ident(reason),'recorded commit and incident ID required')
    # Only a recorded baseline is eligible for review; a record is not proof of production approval.
    need(any(x['target_commit']==known_good for x in chain),'baseline commit not in journal')
    return {'skill':active(root,skill),'target_commit':known_good,'incident_id':reason,'status':'proposal_only','next_action':'Verify current production and known-good evidence; prepare a revert/restore PR from current main, rerun regression tests, seek approval. Never force-push.'}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',default='.')
    sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('discover'); a=sub.add_parser('checkpoint'); a.add_argument('--input',required=True)
    for cmd in ('resume','prioritize','consolidate','rollback'):
        a=sub.add_parser(cmd); a.add_argument('--skill',required=True)
        if cmd=='resume': a.add_argument('--artifact-dir'); a.add_argument('--role',choices=tuple(ROLE_HIDDEN),default='editor')
        if cmd=='consolidate': a.add_argument('--ledger',required=True,action='append')
        if cmd=='rollback': a.add_argument('--known-good',required=True); a.add_argument('--incident',required=True)
    args=p.parse_args()
    try:
        if args.cmd=='discover': result=registry(args.root)
        elif args.cmd=='checkpoint': result=checkpoint(args.root,args.input)
        elif args.cmd=='resume': result=resume(args.root,args.skill,args.artifact_dir,args.role)
        elif args.cmd=='prioritize': result=prioritize(args.root,args.skill)
        elif args.cmd=='consolidate': active(args.root,args.skill); result=consolidate(args.ledger,args.skill)
        else: result=rollback(args.root,args.skill,args.known_good,args.incident)
        print(json.dumps(result,ensure_ascii=False,indent=2)); return 0
    except (ValueError,TypeError,KeyError,OSError,AttributeError) as e:
        print(f'ERROR: {e}',file=sys.stderr); return 2


if __name__=='__main__': sys.exit(main())
