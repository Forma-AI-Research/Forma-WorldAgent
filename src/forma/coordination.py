"""Trace constraints on an image-alignment request back to specific bodies.

Only inspect copies of the pose array. A blocked proposal is never applied
to a scene for render or export. Normal assembly still solves all constraints.
"""
from itertools import product
import numpy as np
from . import clearance
from .common import encode
from .contacts import Boxes,Surfaces

def trace(sets,plan,deltas):
    """Independent separating-axis test using the same rest and swept pieces as pack."""
    groups=[]
    for a,delta in sorted(deltas.items()):
        delta=np.asarray(delta,float)
        if a not in sets or not sets[a] or np.linalg.norm(delta)<.008:continue
        for b,other in sets.items():
            if a==b or not other:continue
            axis=np.array(clearance.directions(sets[a][0][2],other[0][2]))
            extra=plan.get('clearances',{}).get('|'.join(sorted((a,b))),0.)
            contacts={}
            for (p,r,U,s,key),(q,t,V,h,obstacle) in product(sets[a],other):
                if (s and h) or abs(p[2]-q[2])>=r[2]+t[2]+.003:continue
                gap=(.013 if s or h else .009)+extra
                margins=axis@(p-q)[:2]-abs(axis@U)@r[:2]-abs(axis@V)@t[:2]
                current=margins.max()
                after=(margins+axis@delta).max()
                if after>=gap-.0001 or after>=current-.0001:continue
                name=key,obstacle,s or h
                old=contacts.get(name)
                if old and old['shortfall_m']>=gap-after:continue
                contacts[name]=dict(body=key,obstacle=obstacle,stroke=s or h,
                        gap_m=round(float(current),5),shortfall_m=round(float(gap-after),5))
            if not contacts:continue
            ordered=sorted(contacts.values(),key=lambda r:-r['shortfall_m'])
            # Maximum remaining travel of the obstructing owner in this direction.
            unit=delta/np.linalg.norm(delta)
            margin=next((.022 if m.get('ground') else .0004 for m in plan['modules'] if m['id']==b),0.)
            free=[]
            for q,t,V,h,_ in other:
                span=abs(V)@t[:2]
                for j,u in enumerate(unit):
                    if abs(u)<1.e-5:continue
                    f=(plan['room'][j]-q[j] if u>0 else q[j])-span[j]-margin
                    free.append(f/abs(u))
            groups.append(dict(owner=a,neighbor=b,delta_m=delta.round(5).tolist(),
                       neighbor_wall_travel_m=round(float(min(free)),5),
                       constraints=ordered[:5],mesh_at_goal=[],proxy_at_goal=[]))
    return groups

def trace_placement(sc,plan,root,overrides=None):
    fit=plan.get('placement_fit',{})
    wants=fit.get('goals',{}) if overrides is None else overrides
    offsets=fit.get('offsets',{})
    deltas={a:np.subtract(x,offsets[a]) for a,x in wants.items() if a in offsets}
    deltas={a:x for a,x in deltas.items() if np.linalg.norm(x)>=.008}
    if not deltas:return []
    links=trace(clearance.envelopes(sc,plan),plan,deltas)
    if not links:return []
    involved={x[k] for x in links for k in ('owner','neighbor')}
    items=[b for b in sc['bodies'] if b['module'] in involved]
    obs={b['id']:b['module'] for b in items}
    mods={m['id']:m for m in plan['modules']}
    boxes=Boxes(dict(sc,bodies=items))
    surfaces=Surfaces(boxes,root) if (root/'meshes.npz').exists() and (root/'meshes.json').exists() else None
    for a in sorted({x['owner'] for x in links}):
        P=boxes.poses.copy()
        mask=np.array([int(obs[k]==a) for k in boxes.names],np.int32)
        P[mask==1,:2]+=deltas[a]
        proxy=boxes.report(boxes.raw(P,mask))
        mesh=surfaces.pairs(P,mask) if surfaces else []
        def measured(delta):
            moved=dict(bodies=[dict(b,p=(np.array(b['p'])+np.r_[delta,0]).tolist())
                            for b in items if b['module']==a])
            view=clearance.projection(moved,mods[a],sc['camera'],sc['aspect'])['primary']
            if view['actual'] is None:return None
            return round(float(np.mean(np.abs(np.subtract(view['goal'],view['actual'])))),2)
        before=measured([0.,0.]);after=measured(deltas[a])
        for link in links:
            if link['owner']!=a:continue
            b=link['neighbor']
            link['projection_error']=[before,after]
            link['mesh_checked']=surfaces is not None
            for field,rows in [('mesh_at_goal',mesh),('proxy_at_goal',proxy)]:
                link[field]=[[x['a'],x['b']] for x in rows if {obs[x['a']],obs[x['b']]}=={a,b}][:4]
    return sorted(links,key=lambda l:(not l['mesh_at_goal'],not l['proxy_at_goal'],
                                       -l['constraints'][0]['shortfall_m'],l['owner'],l['neighbor']))

def summary(links):
    return [[l['owner'],l['neighbor'],l['delta_m'],l['projection_error'],
            'mesh' if l['mesh_at_goal'] else ('proxy' if l['proxy_at_goal'] else 'envelope'),
            l['constraints'][0]['obstacle']] for l in links[:6]]

def key(link):
    return '|'.join(sorted([link['owner'],link['neighbor']]))

def select(links,requests,moves,counts):
    """Choose one connected pair per correction within the ordinary author slots."""
    candidates=[]
    for link in links:
        a,b=link['owner'],link['neighbor']
        rows=requests.get(a,[])+requests.get(b,[])
        before,after=link['projection_error']
        improvement=before-after if None not in (before,after) else 0.
        explicit=a in moves or any(r.get('remedy')=='placement' for r in requests.get(a,[]))
        visible=any(r.get('remedy')=='shape' for r in rows)
        hard=bool(link['mesh_at_goal'] or link['proxy_at_goal'])
        # Motion envelopes are deliberately conservative. Never displace an
        # unrelated author on that evidence alone. A recurring placement
        # finding or an explicit move can justify a new joint attempt.
        persistent=any(r.get('metric')=='position' and r.get('debt') for r in rows)
        if not (explicit or (hard and (improvement>=5. or (improvement>1. and visible)))
                or (persistent and improvement>1.)):continue
        tried=counts['joint:'+key(link)]
        if tried and not (explicit or persistent):continue
        debt=max([r.get('debt',0) for r in rows] or [0])
        score=(explicit,not tried,hard,visible,min(debt,3),improvement,link['constraints'][0]['shortfall_m'])
        candidates.append((score,link))
    return max(candidates,key=lambda x:x[0])[1] if candidates else None

def guidance(link,plan):
    owners={m['id']:m for m in plan['modules']}
    a,b=link['owner'],link['neighbor']
    poses=[]
    for k in (a,b):
        m=owners[k];p=np.array(m['origin'])+np.r_[plan['placement_fit']['offsets'][k],0.]
        poses.append([k,p.round(4).tolist(),m['size'],m['yaw_deg'],m['wall']])
    return ('\nCoordinated refit. Both owners see this same plan. '+
       a+' needs the world XY delta. Refit its silhouette and attachment points without translating the root in code. '+
       b+' should recover clearance in its own geometry where justified by the photo, including protrusions, connected lines or occluded backs. '
       'The solver will jointly re-place both. Do not shrink blindly, hide bodies, cut travel or remove contacts. '
       'Only mesh_at_goal confirms surface intersection. An envelope alone is conservative. '
       'If no change is warranted keep geometry for the automatic positioning step. '
       'Centers, new local sizes, headings, walls '+encode(poses)+'\nJoint constraints '+encode(link))
