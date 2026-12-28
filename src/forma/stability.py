"""Find upstream contributions to rest error and calibrate sprung link neutral angles.

The solver never edits a running simulation or any trial evidence. A proposed
angular preload is part of the next candidate's real finite USD force drive.
Only a fresh simulation can establish that the new design works.
"""
import math
import numpy as np
from scipy.spatial.transform import Rotation
from .assembly import by_id
from .common import require,sha_bytes,encode

def fingerprint(sc,root):
    # Any change in the mechanical tree invalidates its calibration.
    members=[]
    for b in sc['bodies']:
        if b['root']!=root:continue
        j={k:x for k,x in (b.get('joint') or {}).items() if k!='neutral_deg'}
        members.append([b['id'],b['p'],b['R'],b['mass'],b.get('com'),b.get('shapes'),j])
    return sha_bytes(encode(members).encode())

def bound(b):
    j=b.get('joint')
    if not j or j['type']!='hinge' or j.get('test')!='response' or j['spring']<=0:return 0.
    # Retain at least 30% of the original drive torque at the nominal pose.
    torque_cap=max(3.5,b['mass']*24.)
    margin=min(-j['low'],j['high'])
    return max(0.,min(1.5,.20*margin,math.degrees(.70*torque_cap/j['spring'])))

def apply(plan,sc):
    items=by_id(sc)
    for k,row in plan.get('spring_neutrals',{}).items():
        b=items.get(k)
        if b is None or row['signature']!=fingerprint(sc,b['root']):continue
        v=float(row['degrees'])
        require(math.isfinite(v) and 0<abs(v)<=bound(b)+1.e-10 and bound(b)>0,'invalid angular preload')
        b['joint']['neutral_deg']=v
    return sc

def attribution(sc,trace,issues):
    """Exact sum of ancestor contributions for the failing endpoint at its peak.

    Each link predicts where a rigidly attached nominal endpoint would go.
    Adjacent predictions differ by that joint's own contribution, including
    constraint residual. Signed hinge angles are measured in the parent frame.
    """
    items=by_id(sc)
    with np.load(trace,allow_pickle=False) as pack:
        f=np.asarray(pack['pose'],float);names=list(pack['names'])
    ix={n:i for i,n in enumerate(names)}
    require(f.ndim==3 and f.shape[1:]==(len(ix),7) and np.isfinite(f).all(),'invalid gravity measurement')
    state={}
    def motion(k):
        if k not in state:
            if k in ix:
                v=f[:,ix[k]]
                state[k]=(v[:,:3],Rotation.from_quat(v[:,3:]).as_matrix())
            else:
                b=items[k];require(b['mass']==0,'absent dynamic ancestor')
                state[k]=(np.broadcast_to(b['p'],(len(f),3)),np.broadcast_to(b['R'],(len(f),3,3)))
        return state[k]
    report=[]
    for entry in issues:
        if entry['kind']!='REST':continue
        name=entry['id'];goal=np.array(items[name]['p'])
        t=int(entry['mm_step'])-1
        require(0<=t<len(f),'missing peak step')
        chain=[];key=name
        while key:
            require(key not in chain,'cyclic joint graph')
            chain.append(key)
            key=(items[key].get('joint') or {}).get('parent')
        prev=goal;parts=[]
        error=motion(name)[0][t]-goal
        axis_error=error/max(np.linalg.norm(error),1.e-10)
        for k in reversed(chain):
            b=items[k];j=b.get('joint')
            p,A=motion(k)
            point=p[t]+A[t]@np.asarray(b['R']).T@(goal-b['p'])
            change=1.e3*(point-prev)
            term=dict(id=k,contribution_mm=round(float(np.linalg.norm(change)),6),
                      along_error_mm=round(float(change@axis_error),6),delta_mm=np.round(change,6).tolist())
            if j:
                pr=items[j['parent']];pp,B=motion(j['parent'])
                if j['type']=='hinge':
                    rel=B.transpose(0,2,1)@A@np.array(b['R']).T@pr['R']
                    q=np.degrees(Rotation.from_matrix(rel).as_rotvec()@j['axis'])
                    term.update(unit='deg',neutral_deg=j.get('neutral_deg',0.),spring_Nm_rad=j['spring'],damping_Nms_rad=j['damp'])
                else:
                    offset=p-pp-B@j['pivot']
                    q=np.sum(offset*(B@j['axis']),axis=1)*1.e3
                    term['unit']='mm'
                samples=q[-min(120,len(q)):]
                term.update(steady=round(float(np.median(samples)),7),tail_range=round(float(np.ptp(samples)),7),
                            peak=round(float(q[abs(q).argmax()]),7))
            parts.append(term);prev=point
        require(abs(np.linalg.norm(error)*1000-entry['mm'])<.002,'measurement no longer matches evidence')
        report.append(dict(id=name,step=t+1,total_mm=entry['mm'],components=parts))
    return report

def propose(sc,report,blocked=()):
    """Damped equilibrium correction for small, persistent sag only.

    Do not change free axles, one-sided mechanisms, spring constant, torque
    limits, joint limits, mass, collisions, solver time step or acceptance tests.
    """
    items=by_id(sc);choices={}
    for row in report:
        for term in row['components']:
            k=term['id'];b=items[k];limit=bound(b)
            if k in blocked or limit<.03 or term['along_error_mm']<max(.35,row['total_mm']*.23):continue
            vote=term['along_error_mm']
            if k in choices and vote<=choices[k]['attributed_mm']:continue
            q=term['steady']
            if not .035<=abs(q)<=2.5 or abs(term['peak'])>3.5:continue
            if term['tail_range']>max(.025,.18*abs(q)) or q*term['peak']<=0:continue
            old=float(b['joint'].get('neutral_deg',0.))
            v=round(float(np.clip(old-.80*q,-.999999*limit,.999999*limit)),7)
            if abs(v-old)<.02 or abs(v)<.000001:continue
            choices[k]=dict(signature=fingerprint(sc,b['root']),degrees=v,previous=old,
                           source_endpoint=row['id'],steady_deg=q,attributed_mm=vote,
                           initial_torque_Nm=round(math.radians(v)*b['joint']['spring'],7))
    return choices
