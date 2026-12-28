"""Bounded, deterministic search. Score the projection including the cropped edges."""
from copy import deepcopy
import numpy as np
from .optics import project
from .clearance import cloud
from .fitting import turn
from .editable_parameters import slots,apply

def residual(points,box,cam,aspect):
    uv,z=project(cam,points,(1000.,1000./aspect))
    if not len(z) or np.count_nonzero(z>.1)<.85*len(z):return 1e6
    uv=uv[z>.1]*[1.,aspect]
    raw=np.r_[uv.min(0),uv.max(0)]
    delta=np.abs(np.clip(raw,0,1000)-box)
    # Do not force a piece visible beyond a border where it is cropped in the input.
    crop=np.where((box>8)&(box<992),np.abs(raw-np.clip(raw,0,1000)),0.)
    return float((delta+.8*np.minimum(crop,280.)).mean())

def points(scene,m):
    roots={m['id']+'_'+k for k in m.get('primary',[])}
    group=[b for b in scene['bodies'] if b['module']==m['id'] and (not roots or b['root']in roots)]
    if not group:return None
    p=np.vstack([cloud(b)@np.array(b['R']).T+b['p'] for b in group])
    return p if len(p)and np.isfinite(p).all() else None

def align(review,plan,sc,groups):
    out=deepcopy(review)
    aspect=plan['aspect'];original=plan['camera'];cam=original
    prepared={}
    for m in plan['modules']:
        k=m['id']
        if k=='shell' or not m.get('box'):continue
        if not review.get('change_camera')and k not in groups:continue
        p=points(sc,m)
        if p is not None:prepared[k]=(m,p,np.array(m['box'],float))
    effects=[]
    if review.get('change_camera')and len(prepared)>=3:
        def loss(v):
            errors=[residual(p,t,v,aspect)for m,p,t in prepared.values()]
            return float(np.mean(np.minimum(errors,240.))+.3*np.percentile(np.minimum(errors,400.),85))
        initial=best=loss(original)
        # Search the same trust region as the original camera review.
        proposal=review['camera']
        for alpha in (1.,.5,.25):
            trial=deepcopy(original)
            for key,limit in [('hfov',3.2),('yaw_deg',1.42),('down_deg',1.3),('roll_deg',.65)]:
                trial[key]+=float(np.clip(proposal[key]-original[key],-limit,limit))*alpha
            trial['p']=np.clip(np.asarray(original['p'])+alpha*np.clip(np.subtract(proposal['p'],original['p']),-.13,.13),.08,np.asarray(plan['room'])-.09).tolist()
            score=loss(trial)
            if score<best:cam=trial;best=score
        for key,d in [('hfov',2.),('yaw_deg',.9),('down_deg',.7)]:
            for step in (-1.,-.5,.5,1.):
                trial=dict(cam);trial[key]=original[key]+d*step
                score=loss(trial)
                if score<best:cam=trial;best=score
        if initial-best>.3:
            out['camera']=deepcopy(cam)
            effects.append(dict(module='camera',metric='framing',before=initial,estimated=best))
        else:cam=original;out['change_camera']=False
    moves={r['id']:r for r in out.get('moves',[])}
    for k,rows in groups.items():
        if k not in prepared or not any(r.get('metric')=='position' and r.get('target','primary')=='primary' for r in rows):continue
        m,p,t=prepared[k]
        if m.get('binding')=='opening' or m.get('wall') not in ('free','back','front','left','right'):continue
        action=moves.get(k)
        # Rotation changes invalidate a pure translation model.
        if action and abs(action['yaw_deg']-m['yaw_deg'])>1:continue
        base=best=residual(p,t,cam,aspect)
        if base<4 or base>=1e5:continue
        def score(x):
            return residual(p+np.r_[x,0.],t,cam,aspect)+5.*float(np.linalg.norm(x))
        trial=np.zeros(2)
        axes=[0,1]if m['wall']=='free'else [1]if m['wall']in ('left','right')else [0]
        for length in (.16,.08,.04,.02,.01,.005):
            for a in axes:
                for sign in (-1,1):
                    v=trial.copy();v[a]=np.clip(v[a]+sign*length,-.26,.26)
                    s=score(v)
                    if s<best:trial,best=v,s
        if best<base-max(1.,.07*base):
            moves[k]=dict(id=k,dx=float(trial[0]),dy=float(trial[1]),yaw_deg=m['yaw_deg'])
            effects.append(dict(module=k,metric='position',before=base,estimated=best))
    out['moves']=list(moves.values())
    return out,effects

def separate(code,issues,owner,sc):
    """For a measured local OBB overlap move a loose body horizontally in its own frame."""
    items={b['id']:b for b in sc['bodies']}
    edit=slots(code)
    for fault in sorted(issues,key=lambda x:-x.get('depth_m',0.)):
        if fault.get('kind')!='OBB' or 'direction_move_b' not in fault or fault.get('trial'):continue
        depth=fault.get('depth_m',0.)
        if not 0<depth<=.012:continue
        direction=turn(owner['yaw_deg']).T@np.asarray(fault['direction_move_b'],float)
        if abs(direction[2])>.1:continue
        for side,sign in [('b',1.),('a',-1.)]:
            b=items[fault[side]]
            if b['module']!=owner['id'] or b.get('joint') or b['mass']<=0 or b['id'].removeprefix(owner['id']+'_') in owner.get('primary',[]):continue
            name=b['id'].removeprefix(owner['id']+'_')
            if any(z.get('joint') and z['joint']['parent']==b['id'] for z in items.values()):continue
            edits=[]
            for axis,v in zip('xy',direction[:2]):
                if abs(v)<.01:continue
                options=[p for p in edit.values()if p['field']=='body.'+name+'.position.'+axis]
                if len(options)!=1:edits=[];break
                p=options[0];value=p['value']+float(v)*sign*(depth+.0015)
                if not p['min']<=value<=p['max']:edits=[];break
                edits.append(dict(id=p['id'],value=value))
            if edits:return apply(code,edit,edits),dict(body=b['id'],depth=depth,edits=edits)
    return None,None
