"""Fit actual moving solids, without any semantic object lookup.

All changes are part of the recorded plan. Rebuilding uses the same transforms
as production, then the independent geometry, USD and simulator checks repeat.
"""
from itertools import combinations,product
import numpy as np
from scipy.optimize import milp,LinearConstraint,Bounds
from scipy.sparse import coo_matrix
from .common import require
from .assembly import build,by_id
from .contacts import Boxes,inspect
from .fitting import turn
from .optics import corners

def move(sc,key,delta):
    """Translate a root with its load, or a joint with its pivot and descendants."""
    items=by_id(sc);b=items[key]
    if b['joint']:
        j=b['joint'];par=items[j['parent']]
        j['pivot']=(j['pivot']+np.asarray(par['R']).T@delta).tolist()
    dependents={key}
    edges={x['body']:x['support'] for x in sc['placement_log']}
    for child in items.values():
        if child['joint']:edges[child['id']]=child['joint']['parent']
        elif child['support'] in items:edges[child['id']]=child['support']
    for _ in items:
        new={k for k,v in edges.items() if v in dependents}-dependents
        if not new:break
        dependents.update(new)
    for k in dependents:
        items[k]['p']=(np.array(items[k]['p'])+delta).round(9).tolist()
    return dependents

def apply_local(sc,tweaks):
    for r in tweaks:move(sc,r['body'],np.array(r['delta']))
    return sc

def measure(sc,count):
    scan=inspect(sc,None,count)
    defects=scan['initial']+scan['travel']
    return defects,sum(1+min(x['depth_m'],.12)*45 for x in defects)

def fit_joints(sc):
    """Resolve small manufacturing clashes. A change is legal only if it
    strictly improves the geometric fit and keeps supports and limits intact."""
    log=[];total={}
    failed,value=measure(sc,15)
    for _ in range(15):
        if not failed:break
        options=[];items=by_id(sc)
        for q in sorted(failed,key=lambda e:-e['depth_m']):
            for k,sign in ((q['b'],1.),(q['a'],-1.)):
                b=items[k];j=b['joint']
                if not b['mass'] or (not j and items[q['a']]['root']==items[q['b']]['root']):continue
                if any(s.get('type')=='wheel' for s in b['shapes']):continue
                direction=np.asarray(q['direction_move_b'])*sign
                if not j:
                    direction[2]=0.
                    if np.linalg.norm(direction)<.85:continue
                gap=.0028 if j else .006
                delta=direction*(q['depth_m']+gap)
                limit=.012 if j else .125
                if np.linalg.norm(total.get(k,0.)+delta)>limit:continue
                if j and abs(delta[2])>.00001:
                    linked=Boxes(sc).tree(k)
                    if any(s.get('type')=='wheel' for child in linked for s in items[child]['shapes']):continue
                options.append((np.linalg.norm(delta)*(1+.015*b['mass']),k,delta,q))
        best=None
        for _,k,delta,reason in sorted(options,key=lambda v:v[0])[:14]:
            # Only body poses and joint pivots are written. Keep immutable geometry.
            trial=dict(sc,bodies=[dict(b,joint=dict(b['joint']) if b['joint'] else None) for b in sc['bodies']])
            moved=move(trial,k,delta)
            if reason['a'] in moved and reason['b'] in moved:continue
            issues,score=measure(trial,15)
            if score>=value-1.e-5:continue
            if best is None or score<best[0]:best=(score,issues,trial,k,delta,reason)
            if score==0:break
        if best is None:break
        value,failed,sc,k,delta,reason=best
        total[k]=total.get(k,0.)+delta
        log.append(dict(body=k,delta=delta.tolist(),evidence=reason))
    return log,sc

def cloud(b):
    """Body-space hull samples include decoration beyond the picking shapes."""
    points=[]
    for q in b['shapes']+b['vis']:
        if q.get('t')=='text':continue
        if 'pts' in q or 'verts' in q:
            v=np.array(q.get('pts',q.get('verts')))
            r=q.get('r',0)
            points.append(corners(v.min(0)-r,v.max(0)+r))
        else:
            r=np.array(q['s'])*.5
            points.append(corners(-r,r)@np.array(q['R']).T+q['c'])
    require(points,'no substantial geometry for '+b['id'])
    return np.vstack(points)

def branch_clouds(b):
    """Separate physical parts at rest without deleting their overhangs.
    No split across a single primitive, or across a moving envelope."""
    names=list(dict.fromkeys(q.get('piece') for q in b['shapes']+b['vis'] if q.get('t')!='text'))
    if len(names)<=1:return [cloud(b)]
    return [cloud(dict(b,**{k:[q for q in b[k] if q.get('piece')==name] for k in ('vis','shapes')})) for name in names]

def framing_points(b,m):
    """Light appendages can skew a fit based on the full collision envelope.
    For registration only, use the central silhouette if it already explains
    the allocated width, depth and height. Keep all solids for packing/tests."""
    parts=branch_clouds(b)
    joined=np.vstack(parts)
    world=joined@np.asarray(b['R']).T+b['p']
    if len(parts)<2 or b.get('joint') or not any(q.get('piece') is None for q in b['shapes']):
        return world
    core=cloud(dict(b,**{k:[q for q in b[k] if q.get('piece') is None] for k in ('vis','shapes')}))
    core=core@np.asarray(b['R']).T+b['p']
    R=turn(m['yaw_deg'])
    size=np.asarray(m['size'])
    ext=np.ptp(core@R,axis=0)
    if np.all(ext>=.86*size) and np.any(np.ptp(world@R,axis=0)>size*1.21):
        return core
    return world

def envelopes(sc,plan):
    """Each body has a rest envelope and a separate one per moving ancestor.
    Sweeps are never compared to unrelated simultaneous sweeps."""
    boxes=Boxes(sc);items=boxes.items
    mods={m['id']:m for m in plan['modules']}
    points={};rest={}
    for k,b in items.items():
        if b['module']=='shell':continue
        parts=branch_clouds(b) if plan.get('actions_frozen',False) and not b['joint'] else [cloud(b)]
        rest[k]=[corners(p.min(0),p.max(0)) for p in parts]
        p=np.vstack(rest[k])
        points[k]=corners(p.min(0),p.max(0))
    raw={}
    def add(k,pose,key,part=None):
        b=items[k];m=mods[b['module']]
        R=turn(m['yaw_deg'])
        local=points[k] if part is None else rest[k][part]
        pts=(local@pose[3:].reshape(3,3).T+(pose[:3]-m['origin']))@R
        span=(pts.min(0),pts.max(0))
        uid=(k,key,part)
        if uid in raw:
            lo,hi=raw[uid];span=(np.minimum(lo,span[0]),np.maximum(hi,span[1]))
        raw[uid]=span
    for k in points:
        for part in range(len(rest[k])):add(k,boxes.poses[boxes.ix[k]],'',part)
    for key,_,P,mask in boxes.scans(23):
        for i in np.flatnonzero(mask):
            k=boxes.names[i]
            if k in points:add(k,P[i],key)
    sets={k:[] for k in mods if k!='shell'}
    for (k,stroke,_),(lo,hi) in raw.items():
        b=items[k];m=mods[b['module']]
        R=turn(m['yaw_deg'])
        c=m['origin']+R@((lo+hi)*.5);r=(hi-lo)*.5
        sets[b['module']].append((c,r,R[:2,:2],stroke,k))
    return sets

def assembly_before_pack(plan,modules):
    sc=build(plan,modules)
    for rows in plan.get('local_fit',{}).values():apply_local(sc,rows)
    return sc

def assemble(plan,modules):
    from .workshop import promote
    from .stability import apply
    sc=assembly_before_pack(plan,modules)
    offsets=plan.get('placement_fit',{}).get('offsets',{})
    shifts={}
    for b in sc['bodies']:
        k=b['module']
        if k not in offsets:continue
        delta=[*offsets[k],0.]
        b['p']=(np.array(b['p'])+delta).round(9).tolist()
        shifts[b['root']]=delta
    for lamp in sc['lights']:
        for k,delta in offsets.items():
            if lamp['name'].startswith(k+'_'):
                for field in ('p','target'):
                    lamp[field]=(np.array(lamp[field])+[*delta,0.]).tolist()
                break
    for i,m in enumerate(sc['palette']):
        # Scalar controls and metric UV registration. Retain authored
        # geometry and ignore stale settings after a change of finish type.
        name=m['name']
        style=plan.get('surface_controls',{}).get(name,{})
        finish=dict(plan.get('finishes',{}).get(name,{}))
        if style.get('kind')==m['kind']:
            finish.update({k:style[k] for k in ('detail_gain','seam_gain','registered_seam') if k in style})
        if finish:sc['palette'][i]=dict(m,**finish)
    emitter_clearance(sc,plan)
    if plan.get('emitter_fit'):
        from .emitter_registration import apply as register
        sc=register(sc,plan['emitter_fit'])
    if plan.get('photometry_fit'):
        from .lighting import apply as relight
        relight(sc,plan['photometry_fit'])
    if plan.get('lens_scatter'):
        sc['lens_scatter']=float(np.clip(plan['lens_scatter'],0,.55))
    sc.update(auto_offsets=shifts,separation_log=plan.get('local_fit',{}))
    return apply(plan,promote(sc,plan))

def directions(U,V):
    axes=[];seen=set()
    for n in np.column_stack((U,V)).T:
        for u in (n,-n):
            k=tuple(np.round(u,7))
            if k not in seen:seen.add(k);axes.append(u)
    return axes

def pack(plan,modules,cache=None):
    """Translation-only packing with actual geometry, disjunctive separating
    planes, per-height bounds and independent paths. No scaling of mechanisms."""
    sc=assembly_before_pack(plan,modules)
    sets=cache.envelopes(sc,plan,envelopes) if cache else envelopes(sc,plan)
    pins=cache.pins(plan) if cache else {}
    mods=plan['modules'][1:];room=np.array(plan['room'][:2],float)
    n=len(mods)
    goals=plan.get('goal_xy',{}).copy()
    if plan.get('match_primary'):
        for m in mods:
            if m['id'] not in goals:
                goals[m['id']]=sightline(sc,m,plan['camera'],plan['aspect']).round(5).tolist()
    if plan.get('v08'):
        from .spatial import wall_target
        for m in mods:
            k=m['id'];target=wall_target(m,sets[k],room)
            if target:
                axis,dist=target
                move=list(goals.get(k,[0.,0.]))
                move[axis]=dist
                if m.get('binding')=='opening':move[1-axis]=0.
                goals[k]=move
    # Subsumed separation constraints need not introduce new binary variables.
    pair_rows=[]
    for i,j in combinations(range(n),2):
        ka,kb=mods[i]['id'],mods[j]['id']
        dist=plan.get('clearances',{}).get('|'.join(sorted((ka,kb))),0.)
        axes=np.array(directions(sets[ka][0][2],sets[kb][0][2]))
        req=[]
        for (p,r,U,a,_),(q,s,V,b,_) in product(sets[ka],sets[kb]):
            if a and b or abs(p[2]-q[2])>=r[2]+s[2]+.003:continue
            gap=(.013 if a or b else .009)+dist
            rhs=(abs(axes@U)@r[:2]+abs(axes@V)@s[:2])-axes@(p-q)[:2]+gap
            if min(rhs)<-2.1:continue
            if any(np.all(rhs<=v+.000001) for v in req):continue
            req=[v for v in req if not np.all(rhs>=v-.000001)]
            req.append(rhs)
        pair_rows.extend((i,j,axes,v) for v in req)
    def solve(distance,growth,elastic=False):
        lb=[];ub=[];cost=[];binary=[];constraints=[]
        def var(lo,hi,c=0,b=0):
            lb.append(lo);ub.append(hi);cost.append(c);binary.append(b)
            return len(lb)-1
        def ge(row,rhs):constraints.append((row,rhs))
        def limits(row):
            a=z=0.
            for k,c in row.items():
                t,v=lb[k]*c,ub[k]*c
                a+=min(t,v);z+=max(t,v)
            return a,z
        ext=[var(0,min(.12*r,growth),8.) for r in room]
        ids=[]
        for i,m in enumerate(mods):
            k=m['id'];dim=sets[k]
            lo=np.min([c[:2]-abs(U)@s[:2] for c,s,U,_,_ in dim],0)
            hi=np.max([c[:2]+abs(U)@s[:2] for c,s,U,_,_ in dim],0)
            gap=(.022 if m['ground'] else .0004)
            sides=np.array(plan.get('margins',{}).get(k,[0.,0.,0.,0.]))
            if elastic:
                # Allow a conservatively estimated swept bound beyond the wall
                # during layout only. Test every solid and motion exactly below.
                dim=[p for p in dim if not p[3]]
                lo=np.min([c[:2]-abs(U)@s[:2] for c,s,U,_,_ in dim],0)
                hi=np.max([c[:2]+abs(U)@s[:2] for c,s,U,_,_ in dim],0)
            wanted=np.array(goals.get(k,[0.,0.]))
            shifts=[]
            for axis in range(2):
                fixed=m['wall'] in (('left','right') if axis==0 else ('front','back'))
                near=m['wall'] in ('left','front')
                weight=(3.3 if fixed else 1.)*(1.33 if max(m['size'])>1.25 else 1.)
                if plan.get('v08') and m.get('binding'):
                    if fixed:weight*=8.
                    if m['binding']=='opening':weight*=6.
                # Rebalance a contested displacement together. No wall,
                # separation plane or swept path is removed or relaxed here.
                joint=plan.get('joint_fit',{})
                if k==joint.get('owner'):weight*=2.6
                elif k==joint.get('neighbor'):weight*=.72
                lmargin=gap+sides[axis];rmargin=gap+sides[axis+2]
                shift=var(max(-distance,lmargin-lo[axis]),min(distance,room[axis]+ub[ext[axis]]-hi[axis]-rmargin))
                if k in pins:
                    old=pins[k][axis]
                    if not lb[shift]-.000001<=old<=ub[shift]+.000001:return None
                    lb[shift]=ub[shift]=float(np.clip(old,lb[shift],ub[shift]))
                if lb[shift]>ub[shift]:return None
                shifts.append(shift)
                ge({shift:-1.,ext[axis]:1.},hi[axis]+rmargin-room[axis])
                for step,factor in [(0.,1.),(.055,1.),(.18,2.7),(.36,4.)]:
                    x=var(0.,distance+growth+.65,weight*factor)
                    for sign in (-1,1):
                        row={shift:sign,x:1.}
                        if fixed and not near:row[ext[axis]]=-sign
                        ge(row,sign*wanted[axis]-step)
            ids.append(shifts)
        for i,j,axes,req in pair_rows:
            options=[];safe=False
            for u,rhs in zip(axes,req):
                row={ids[i][k]:u[k] for k in (0,1)}
                row.update({ids[j][k]:-u[k] for k in (0,1)})
                low,high=limits(row)
                if low>=rhs:safe=True;break
                if high>=rhs or elastic:options.append((row,rhs,rhs-low+1.e-6))
            if safe:continue
            if not options:return None
            if elastic:
                excess=var(0.,.78,25.)
                for row,_,_ in options:row[excess]=1.
            if len(options)==1:ge(*options[0][:2]);continue
            flags=[]
            for row,rhs,M in options:
                v=var(0,1,0.,1);flags.append(v)
                ge({**row,v:-M},rhs-M)
            ge({v:1. for v in flags},1.)
        A,B,C=zip(*[(i,j,c) for i,(row,_) in enumerate(constraints) for j,c in row.items() if abs(c)>1.e-10])
        mat=coo_matrix((C,(A,B)),shape=(len(constraints),len(lb))).tocsc()
        lows=np.array([q for _,q in constraints])
        sol=milp(cost,integrality=binary,bounds=Bounds(lb,ub),
                 constraints=LinearConstraint(mat,lows,np.inf),options=dict(time_limit=4.,mip_rel_gap=.005))
        if sol.x is None or min(mat@sol.x-lows)<-1.e-5:return None
        return sol.x[ids],sol.x[ext],sol.fun
    result=None
    initial=sorted(pins)
    if pins:
        args=(1.,0.)
        result=solve(*args)
        if result is None:pins={}
    if result is None:
        for args in ((.32,0.),(.68,.39),(1.,.84),(.85,.42,True)):
            result=solve(*args)
            if result is not None:break
    if cache:cache.pack_log.append(dict(requested=initial,pinned=sorted(pins),fallback=bool(initial and not pins)))
    if result is None:
        # A conservative box can enclose empty space. Use the measured
        # SAT/triangle contacts in the main loop for sparse or interlocking parts.
        return dict(strategy='detailed contacts required',constraints=len(pair_rows),
                    offsets=goals,extension=[0.,0.])
    moves,extension,cost=result
    return dict(strategy='per-body swept envelopes' if len(args)==2 else 'envelope refinement required',constraints=len(pair_rows),goals=goals,
                offsets={m['id']:moves[i].round(6).tolist() for i,m in enumerate(mods)},
                extension=extension.round(5).tolist(),cost=round(float(cost),6))

def projection(sc,m,cam,aspect):
    """Project the measured primary body and its links independently of props."""
    from .optics import project
    selected=[b for b in sc['bodies'] if b['module']==m['id']]
    if not selected:return {}
    def screen(bodies):
        if not bodies:return None
        pts=np.vstack([cloud(b)@np.asarray(b['R']).T+b['p'] for b in bodies])
        uv,depth=project(cam,pts,(1000.,1000./aspect))
        uv=uv[depth>.10]*[1.,aspect]
        if not len(uv):return None
        return np.clip(np.r_[uv.min(0),uv.max(0)],0,1000).round(1).tolist()
    roots={m['id']+'_'+k for k in m.get('primary',[])}
    main=screen([b for b in selected if not roots or b['root'] in roots])
    targets={'primary':dict(goal=m['box'],actual=main)}
    for n,rect in m.get('details',{}).items():
        group=[b for b in selected if b['root']==m['id']+'_'+n]
        targets[n]=dict(goal=rect,actual=screen(group))
    return targets

def projected_parts(sc,m,cam,aspect):
    """Axis-aligned projected extents and front-image direction of the long
    axis for individual branches. These include hidden continuations."""
    from .optics import project
    rows=[]
    for part in m.get('structures',[]):
        pts=[]
        for b in sc['bodies']:
            if b['root']!=m['id']+'_'+part['parent']:continue
            vis=[v for v in b['vis'] if v.get('piece')==part['name'] and v['t']!='text']
            if vis:pts.append(cloud(dict(b,shapes=[],vis=vis))@np.asarray(b['R']).T+b['p'])
        if not pts:continue
        uv,z=project(cam,np.vstack(pts),(1000.,1000./aspect))
        uv=uv[z>.10]*[1.,aspect]
        if len(uv)<2:continue
        # Use a principal direction through the projected part. The two
        # centres are descriptive landmarks, not kinematic endpoints.
        _,axes=np.linalg.eigh(np.cov(uv.T))
        axis=axes[:,-1]
        if axis[np.argmax(abs(axis))]<0:axis=-axis
        d=uv@axis
        l,h=np.percentile(d,[18,82])
        row=np.r_[uv.min(0),uv.max(0),np.median(uv[d<=l],axis=0),np.median(uv[d>=h],axis=0)]
        rows.append([part['name'],row.round(1).tolist()])
    return rows

def sightline(sc,m,cam,aspect):
    """Fit a modest change of translation in floor space using actual geometry."""
    from scipy.optimize import least_squares
    from .optics import project
    roots={m['id']+'_'+k for k in m.get('primary',[])}
    bodies=[b for b in sc['bodies'] if b['module']==m['id'] and b['root'] in roots]
    if not bodies or not m.get('ground') or m.get('profile') not in ('solid','irregular'):return np.zeros(2)
    cloud3=np.vstack([framing_points(b,m) for b in bodies])
    target=np.asarray(m['box'])
    # Projection extrema suffice. The convex hull preserves these away from the near plane.
    if len(cloud3)>420:
        from scipy.spatial import ConvexHull,QhullError
        try:cloud3=cloud3[ConvexHull(cloud3).vertices]
        except QhullError:pass
    limits=np.ones(2)*.30
    if m['wall'] in ('left','right'):limits[0]=.036
    if m['wall'] in ('front','back'):limits[1]=.036
    def error(delta):
        p,z=project(cam,cloud3+[*delta,0],(1000,1000/aspect))
        p=p*[1,aspect]
        bbox=np.clip(np.r_[p.min(0),p.max(0)],0,1000)
        return np.r_[(bbox-target)/[19,18,19,12],delta/(.74*limits)]
    initial=error(np.zeros(2))
    if np.linalg.norm(initial)<1.10 or np.linalg.norm(initial)>22:return np.zeros(2)
    fit=least_squares(error,[0.,0.],bounds=(-limits,limits),loss='soft_l1',max_nfev=14)
    return fit.x if np.linalg.norm(fit.fun)<np.linalg.norm(initial)*.90 else np.zeros(2)

def emitter_clearance(sc,plan):
    """Avoid a broad emitter crossing a translucent surface. Keep the emitter
    parallel and entirely on its subject side of a wall-mounted volume."""
    room=np.array(plan['room'])
    thin={}
    for m in plan['modules'][1:]:
        if (not m.get('ground') or m['size'][2]>.60*room[2]) and m.get('wall') in ('left','right','back','front'):
            k=int(m['wall'] in ('front','back'))
            if m['size'][1]>.62 or m['size'][0]<.56:continue
            group=[b for b in sc['bodies'] if b['module']==m['id']]
            if not group:continue
            points=np.vstack([cloud(b)@np.asarray(b['R']).T+b['p'] for b in group])
            thin[m['id']]=(k,points.min(0),points.max(0))
    adjustments=[]
    for index,src in enumerate(sc['lights']):
        if min(src['size'])<.58:continue
        light=dict(src)
        c=np.asarray(src['p'],float);d=np.array(src['target'])-c
        axis=int(np.argmax(abs(d)))
        if axis==2 or abs(d[axis])<.65*np.linalg.norm(d):continue
        sign=1 if d[axis]>0 else -1
        distance=abs(c[axis]-(0. if sign>0 else room[axis]))
        if distance>.86:continue
        for owner,(k,lo,hi) in thin.items():
            if k!=axis or not lo[1-k]-.18<c[1-k]<hi[1-k]+.18:continue
            if not lo[2]-.12<c[2]<hi[2]+.12:continue
            front=hi[k] if sign>0 else lo[k]
            if abs(front-c[k])>.81:continue
            prior=c.copy()
            c=c.copy();c[k]=sign*max(sign*front+.13,sign*c[k])
            c[2]=np.clip(c[2],.1,room[2]-.10)
            aim=c.copy();aim[k]+=sign*max(.43,abs(d[k]))
            light.update(p=c.round(6).tolist(),target=aim.round(6).tolist())
            sc['lights'][index]=light
            adjustments.append(dict(light=src['name'],owner=owner,original=prior.tolist(),position=light['p']))
    sc['emitter_clearances']=adjustments

def balance_check(sc):
    """Is the load over the supporting face(s) at rest? This catches a
    thin part balanced on a single corner before paying for full simulation.
    Skip assemblies, rolling contacts and non-planar supports without evidence.
    """
    from scipy.spatial import ConvexHull,QhullError
    rows=[]
    linked={b['root'] for b in sc['bodies'] if b['joint']}
    loaded={b['support'] for b in sc['bodies'] if b.get('support') not in (None,'floor','auto')}
    for b in sc['bodies']:
        if b['id'] in linked|loaded or not b['mass'] or not b.get('support'):continue
        shapes=b['shapes']
        if len(shapes)<2 or any(s.get('type')=='wheel' for s in shapes):continue
        R=np.asarray(b['R'])
        vertices=np.vstack([(corners(*[sign*np.asarray(s['s'])*.5 for sign in (-1,1)])@np.asarray(s['R']).T+s['c'])@R.T for s in shapes])
        low=vertices[:,2].min()
        feet=vertices[vertices[:,2]<low+.00019,:2]
        if len(feet)<3:continue
        com=b.get('com')
        if com is None:
            com=np.average([s['c'] for s in shapes],axis=0,weights=[np.prod(s['s']) for s in shapes])
        center=R@com
        try:eq=ConvexHull(feet).equations
        except QhullError:continue
        error=float(np.max(eq[:,:2]@center[:2]+eq[:,2]))
        if error>.00045:
            rows.append(dict(id=b['id'],outside_support_mm=round(error*1000,3),
                             com_local=np.round(com,5).tolist(),min_z=round(float(low),6)))
    return rows

def static_loads(sc):
    """Predict an unsupported swing or fall at q=0 using the complete subtree.

    A diagnostic only. Never change support, inertia, a link's travel or which
    tests run. Contacts, friction and all finite-time dynamics are remeasured
    in the independent simulator.
    """
    items=by_id(sc)
    moving=[b for b in items.values() if b['joint']]
    if not moving:return []
    trees=Boxes(sc)
    def centroid(b):
        c=b.get('com')
        if c is None:
            c=np.average([s['c'] for s in b['shapes']],axis=0,
                         weights=[np.prod(s['s']) for s in b['shapes']])
        return np.asarray(b['p'])+np.asarray(b['R'])@c
    moments={k:centroid(b) for k,b in items.items() if b['mass']}
    result=[]
    for b in moving:
        j=b['joint'];key=b['id'];parent=items[j['parent']]
        axis=np.asarray(parent['R'])@j['axis']
        family=[items[c] for c in trees.tree(key)]
        if any(s.get('type')=='wheel' for c in family for s in c['shapes']):continue
        mass=sum(c['mass'] for c in family)
        weight=np.array([0.,0.,-mass*9.81])
        rel=sum((moments[c['id']]-b['p'])*c['mass'] for c in family)/mass
        hinge=j['type']=='hinge'
        value=float((np.cross(rel,weight) if hinge else weight)@axis)
        if abs(value)<(max(.00006,.00008*mass*9.81) if hinge else .0008):continue
        distance=j['high'] if value>0. else -j['low']
        threshold=np.deg2rad(.55) if hinge else .00125
        if hinge:distance=np.deg2rad(distance)
        if distance<threshold or abs(value)<=j['spring']*threshold:continue
        info=dict(id=key,unit='Nm' if hinge else 'N',generalized_gravity=round(value,6),
                  loaded_kg=round(mass,5),spring_per_SI=j['spring'],limits=[j['low'],j['high']])
        if hinge:
            # Positive scalar shift along the gradient makes torque more positive.
            gradient=mass*np.cross([0.,0.,-9.81],axis)
            change=-gradient*(value/float(gradient@gradient))
            info['balance_loaded_com_delta_local_m']=np.round(np.array(b['R']).T@change,6).tolist()
        result.append(info)
    return result
