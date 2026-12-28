"""Physical trial design, remeasurement, trace verification, portable retest."""
from pathlib import Path
import math,os,sys,time,shutil,zipfile,collections
import numpy as np
from .common import Job,BASE,read,dump,require,sha,encode,atomic
from .assembly import by_id,summary,bounds
from . import remote
from .criteria import visual_criteria
from .contacts import Boxes,Surfaces,replay

def supported_payload(bodies,k):
    """Mass carried by the part in its resting pose. No geometry is modified.

    Follow explicit support relations which have vertically adjoining contact
    proxies. A disconnected part, a hanging link or a fixed attachment cannot
    justify extra lifting force. Ignore cycles and count each load only once.
    """
    from .assembly import ext
    def adjacent(lower,upper):
        for s in lower.get('shapes',()):
            a,b=ext(lower,s)
            for t in upper.get('shapes',()):
                c,d=ext(upper,t)
                if abs(c[2]-b[2])>.002:continue
                if np.all(np.minimum(b[:2],d[:2])>np.maximum(a[:2],c[:2])):return True
        return False
    found={k};pending=[k];result=[]
    while pending:
        parent=pending.pop()
        for name,v in sorted(bodies.items()):
            if (name in found or v.get('support')!=parent or v.get('joint')
                or not v.get('mass',0)>0 or not adjacent(bodies[parent],v)):continue
            found.add(name);pending.append(name);result.append(name)
    return sorted(result)

def configure(sc):
    b=by_id(sc)
    free=[k for k,v in b.items() if v['mass'] and not v['joint']]
    links=[v for v in b.values() if v['joint']]
    stroke=[v for v in links if v['joint']['test']=='stroke']
    from .contact_fit import textile,orientation
    palette={m['name']:m for m in sc.get('palette',[])}
    parents={link['root'] for link in links if 'root' in link}
    soft=[v for v in b.values() if v['id'] in free and v['id'] not in parents and v['mass']<=12 and
          (any(s['t']=='soft' for s in v['vis']) or v.get('padded_contact') or textile(v,palette))]
    def role(v):
        if v.get('padded_contact'):return v['padded_contact']['orientation']
        authored=[s for s in v['vis'] if s['t']=='soft']
        if not authored:return orientation(v)
        s=max(authored,key=lambda a:float(np.prod(a['s'])))
        a=np.asarray(v['R'])@s['R']
        vertical=abs(a[2,int(np.argmin(s['s']))])<.65
        return 'back' if vertical else 'flat'
    def area(v):return max(sorted(s['s'])[-1]*sorted(s['s'])[-2] for s in v['shapes'])
    supporters={v.get('support') for v in b.values() if v.get('support')}
    flat=sorted([v for v in soft if role(v)=='flat'],
                key=lambda v:(v['id'] not in supporters,area(v)),reverse=True)
    back=sorted([v for v in soft if role(v)=='back'],key=area,reverse=True)
    # Cover a loose horizontal article, an upright one and a loaded support
    # first. Independent instances can hit different neighbours in motion.
    priority=flat[:1]+back[:1]+[v for v in flat if v['id'] in supporters][:1]
    ordered_targets={v['id']:v for v in [*priority,*flat,*back]}
    stress=[]
    for k,v in list(ordered_targets.items())[:8]:
        if role(v)=='back':
            stress.append(dict(action='tip',id=k))
            continue
        payload=supported_payload(b,k)
        for event in ['lift','release']:
            case=dict(action=event,id=k)
            if payload:case['payload']=payload
            stress.append(case)
    # Choose a substantial example of each movement before repeating a motion.
    # A drawer, lift and swinging front need different demonstrations.
    def travel(v):
        j=v['joint'];span=max(abs(j['low']),abs(j['high']))
        if j['type']=='slide':return span
        radius=max(np.linalg.norm(q['c'])+.5*max(q['s']) for q in v['shapes'])
        return float(2*radius*math.sin(min(math.pi,math.radians(span))*.5))
    def family(v):
        j=v['joint'];axis=np.asarray(b[j['parent']]['R'])@j['axis']
        return (j['type'],abs(float(axis[2]))>=.75)
    def priority(v):
        return math.sqrt(max(area(v),.0001))*min(1.,travel(v))
    remaining=sorted(stroke,key=priority,reverse=True)
    ordered=[];families=collections.Counter();owners=collections.Counter()
    while remaining:
        def merit(v):
            f=family(v)
            novelty=(families[f]==0 and travel(v)>=.05)
            return (novelty,priority(v)/(1+owners[v['module']]*2)/(1+families[f]))
        v=max(remaining,key=merit)
        ordered.append(v);remaining.remove(v)
        families[family(v)]+=1;owners[v['module']]+=1
    cases=[(o['id'],'cycle') for o in ordered]
    if flat:cases.insert(3,(flat[0]['id'],'drag'))
    if not cases:cases=[(v,'drag') for v in free]
    require(cases,'no demonstrable actions')
    cuts=[129,129,129,129,128,128,128]
    shots=[dict(id=cases[i%len(cases)][0],action=cases[i%len(cases)][1],frames=n) for i,n in enumerate(cuts)]
    return dict(views=['Reference']+['Detail%02d'%(i+1) for i in range(len(sc.get('views',[])))],shots=shots,stress=stress)

def migration_set(sc,config):
    b=by_id(sc);keys=[]
    for j in ('hinge','slide'):
        group=[v for v in b.values() if v['joint'] and v['joint']['type']==j and v['joint']['test']=='stroke']
        if group:keys.append(max(group,key=lambda v:max(abs(v['joint']['low']),abs(v['joint']['high'])))['id'])
    free=[k for k,v in b.items() if not v['joint'] and v['mass']>0]
    if free:keys.append(config['stress'][0]['id'] if config['stress'] else min(free,key=lambda k:abs(b[k]['mass']-1)))
    require(keys,'no portability tests')
    return dict(subset=keys)
def protocol(sc):
    cfg=configure(sc)
    visual=visual_criteria(sc.get('actions_frozen',False))
    return dict(revision='v1',gravity=dict(hz=120,steps=1200,origin_peak_mm_lt=2,peak_rotation_deg_lt=1),
      geometry=dict(moving_and_all_other_bodies=True,include_direct_links=True,all_motion_samples=True,stroke_samples=181,tolerance_m=.000001),
      drag=dict(coverage='ALL dynamic bodies',force_coefficients=[1,8],free_gt_mm=2,angle_gt_deg=1,slide_gt_mm=10,
                short_slide_gt_mm=1,button_gt_mm=.3),
      travel=dict(parent_tilt_deg_lt=1,hinge_error_deg_lt=.85,slide_error_mm_lt=1.9,button_error_mm_lt=.24),
      timeline=dict(cycles=2,min_steps=480,peak_shift_mm_lt=2),
      response=dict(hinge_gt_deg=1,slide_gt_m='min(.004, .25 x largest absolute limit)'),
      visual=visual,
      scope=cfg,portable=migration_set(sc,cfg))

def run_test(job,root,mode,cfg):
    for attempt in range(3):
        dest=root/(mode if not attempt else mode+'_retry'+str(attempt))
        try:
            report=remote.request(root,dest,mode,job,cfg,timeout=3400)
            return dest,report
        except (TimeoutError,ValueError,RuntimeError,zipfile.BadZipFile,OSError) as error:
            job.event('isaac.transport_failed',mode=mode,attempt=attempt+1,error=str(error)[:350])
            if attempt==2:raise
            time.sleep(8*(attempt+1))
def verify(root,folder,sc,info,mode,cfg):
    from pxr import Usd
    digest=sha(root/'scene.usd')
    ids=by_id(sc)
    dynamic=[k for k,b in ids.items() if b['mass']>0]
    alltested=cfg.get('subset',dynamic)
    is_full=mode=='full'
    protocol_view=protocol(sc)
    expected_steps=240 if mode=='portable' else 1200
    checks={};failures=[]
    require(info['sha256']==digest and info['status']=='DONE','USD version mismatch')
    require(info['counts']['dynamic']==len(dynamic) and info['counts']['joints']==summary(sc)['joints'],'actor count mismatch')
    binding=read(folder/'target_binding.json')
    require(binding['version']==digest and binding['unique']==binding['bodies']==len(dynamic),'force binding count')
    require(binding['paths']=={k:'/World/Objects/'+k for k in dynamic},'force binding path')
    require(binding['verified_starts']>=1 and set(binding['force_calls'])<=set(dynamic),'invalid actor revalidation')
    checks['targets']=dict(bodies=len(dynamic),unique=binding['unique'],verified_starts=binding['verified_starts'],
                           force_applications=sum(binding['force_calls'].values()))
    g=read(folder/'gravity.json')
    require(g['steps']==expected_steps and g['hz']==120 and set(g['per_body'])==set(dynamic),'gravity coverage')
    stage=Usd.Stage.Open(str(root/'scene.usd'))
    boxes=Boxes(sc);mesh=Surfaces(boxes,root,stage)
    def check_trace(name,count):
        row=replay(boxes,mesh,folder,name,count,digest)
        dump(folder/(name+'_contacts.json'),row)
        checks[name]={k:v for k,v in row.items() if k not in ('pose_index','collisions')}
        for hit in row['collisions']:
            failures.append(dict(**hit,trial=name))
        return row
    row=check_trace('gravity',expected_steps)
    require(abs(row['peak_mm']-g['peak_mm'])<.001 and abs(row['peak_deg']-g['peak_deg'])<.001,'trajectory mismatch')
    for k,rec in sorted(g['per_body'].items(),key=lambda x:-x[1]['mm']):
        if rec['mm']>=2 or rec['deg']>=1:
            failures.append(dict(kind='REST',id=k,**rec,root=ids[k]['root'],
                        target='Keep all origins under 2 mm and all turns under 1 degree over 10 s of gravity; inspect root/support COM and joint balance.'))
    if g['passed']:
        drag=read(folder/'drag.json');strokes=read(folder/'travel.json');responses=read(folder/'response.json')
        require(set(drag)==set(alltested),'missing native pick test')
        expected_strokes={k for k in alltested if ids[k]['joint'] and ids[k]['joint']['test']=='stroke'}
        require(set(strokes)==expected_strokes,'missing travel case')
        require(set(responses)=={k for k in alltested if ids[k]['joint']}-expected_strokes,'missing mechanism response test')
        picks=drags=boost=0
        for k,v in drag.items():
            j=ids[k]['joint'];last=v['attempts'][-1]
            threshold=.002
            if j:
                length=max(abs(j['low']),abs(j['high']))
                threshold=1 if j['type']=='hinge' else .0003 if length<.01 else .001 if length<.064 else .01
            ray=last.get('raycast')=='/World/Objects/'+k
            ok=ray and len(last.get('values',()))==124 and max(map(abs,last['values']))>threshold and last.get('force_coefficient') in [1.,8.]
            picks+=int(ray);drags+=int(ok);boost+=int(ok and last['force_coefficient']>1)
            if not ok:failures.append(dict(kind='PICK' if not ray else 'DRAG',id=k,
                  requirement=threshold,unit=last.get('unit'),attempts=[{t:q.get(t) for t in ['reason','peak','force_coefficient','raycast']} for q in v['attempts']],
                  detail='Ensure exposed collider, leverage, clear path, plausible mass and damping. Do not immobilize.'))
        checks['native']=dict(expected=len(alltested),picked=picks,dragged=drags,boosted=boost)
        passed=0
        for k,v in strokes.items():
            j=ids[k]['joint'];last=v['attempts'][-1];tests=last.get('tests',[])
            goals=[float(x) for x in (j['low'],j['high']) if x!=0]
            tol=.85 if j['type']=='hinge' else .00024 if max(map(abs,goals))<.01 else .0019
            good=len(goals)==len(tests)
            metrics=[]
            for goal,t in zip(goals,tests):
                op=t['outbound'];cl=t['returning']
                valid=abs(goal-op['end'])<tol and abs(cl['end'])<tol and max(op['peak_tilt_deg'],cl['peak_tilt_deg'])<1
                good=good and valid and len(op['response'])==op['steps'] and len(cl['response'])==cl['steps']
                metrics.append(dict(goal=goal,opened=op['end'],closed=cl['end'],max_tilt_deg=max(op['peak_tilt_deg'],cl['peak_tilt_deg']),
                         shift_mm=max(op['peak_shift_mm'],cl['peak_shift_mm'])))
            if good:passed+=1
            else:failures.append(dict(kind='FORCE_TRAVEL',id=k,tolerance=tol,measurements=metrics,reason=last.get('reason'),
                        detail='End errors must both be within tolerance, parent tilt <1 degree. Fix obstruction, balance, weight, support footprint or mechanical parameters.'))
        checks['stroke']=dict(tested=len(strokes),passed=passed)
        for k,v in responses.items():
            j=ids[k]['joint'];tol=1 if j['type']=='hinge' else min(.004,max(abs(j['low']),abs(j['high']))*.25)
            if max(map(abs,v['values']))<=tol:
                failures.append(dict(kind='RESPONSE',id=k,measured=v['peak'],required=tol,unit=v['unit']))
        checks['response']=dict(tested=len(responses),passed=len(responses)-sum(a['kind']=='RESPONSE' for a in failures))

        if not failures:
            require(all(binding['force_calls'].get(k,0)>0 for k in alltested if ids[k]['joint']),'missing directed force samples')
        if is_full:
            # Snapshot before adding full-only stress, rendering and restart tests.
            dump(folder/'pilot_verified.json',dict(mode='pilot',version=digest,passed=not failures,
                 checks=checks,issues=failures))
            plays=read(folder/'play.json')
            require(len(plays)==2,'missing timeline cycles')
            for it in plays:
                require(it['steps']>=480 and it['elapsed_s']>=3.9 and it['samples']>0,'timeline stalled')
                if it['max_mm']>=2:failures.append(dict(kind='RESTART',id=it['peak_body'],measurement=it))
            checks['timeline']=plays
            require(len(info.get('renders',[]))==len(cfg['views']),'missing renderer evidence')
            for r in info['renders']:require(sha(folder/r['file'])==r['sha256'],'RTX preview checksum')
            checks['renders']=info['renders']
            if not failures:
                require(len(info.get('stress',[]))==len(cfg['stress']),'missing stress records')
                for x,case in zip(info['stress'],cfg['stress']):
                    require(x['id']==case['id'] and x['action']==case['action'] and x['steps']==410,'wrong stress')
                    if case.get('payload'):
                        carried=sum(ids[n]['mass'] for n in case['payload'])
                        forces=x.get('payload_up_n',[])
                        require(x.get('payload')==case['payload'] and len(forces)==76 and
                                abs(x['carried_kg']-carried)<1e-6 and
                                all(0<=f<=9.81*carried+1e-5 for f in forces) and
                                all(f==0 for f in forces[:13]),'stress load exceeds recorded weight')
                    if x['peak_m']<=.002:failures.append(dict(kind='STRESS',id=x['id'],observed=x,
                        detail='Assess the supported weight, access, contacts and obstructions. Reducing mass reduces applied force and can unbalance the stack.'))
                    check_trace(x['name'],410)
                clips=info.get('shots',[])
                require(len(clips)==7 and sum(c['frames'] for c in clips)==900 and all(c['held_frames']==0 for c in clips),'incomplete motion')
                require(all(c['id']==x['id'] and c['frames']==x['frames'] and c['action']==x['action'] for c,x in zip(clips,cfg['shots'])),'wrong actions')
                check_trace('demo',900)
    if is_full and not g['passed']:
        require(failures,'gravity failed without evidence')
        dump(folder/'pilot_verified.json',dict(mode='pilot',version=digest,passed=False,checks=checks,issues=failures))
    report=dict(mode=mode,version=digest,passed=not failures,checks=checks,issues=failures)
    dump(folder/'verified.json',report)
    return report
def test(job,root,sc,mode):
    cfg=configure(sc)
    if mode=='portable':cfg=migration_set(sc,cfg)
    if mode=='pilot':cfg={}
    path,info=run_test(job,root,mode,cfg)
    job.event('isaac.inspect',mode=mode,source=sha(root/'scene.usd'))
    report=verify(root,path,sc,info,mode,cfg)
    if mode=='full' and 'demo' in report['checks']:
        job.event('stress.verified',revision=root.name,exercises=len(cfg['stress']),sampled_motion=900,
                  collisions=sum(x.get('trial','').startswith(('stress_','demo')) for x in report['issues']))
    job.event('isaac.verified',mode=mode,passed=report['passed'],issues=len(report['issues']),counts=info['counts'],
           gravity_mm=report['checks']['gravity']['peak_mm'],gravity_deg=report['checks']['gravity']['peak_deg'])
    return path,report
