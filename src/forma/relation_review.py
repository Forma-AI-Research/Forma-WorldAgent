"""Observable diagnostics to direct the existing visual reviewer, never synthetic scores."""
import numpy as np
from PIL import Image
from .common import dump,encode
from .fitting import turn,WALLS

def tonal(path,aspect):
    with Image.open(path) as im:
        rgb=np.asarray(im.convert('RGB').resize((640,max(30,round(640/aspect))),Image.Resampling.BOX),float)
    y=rgb@[.2126,.7152,.0722]
    def features(p):
        return np.r_[np.percentile(p,[10,50,90]),np.mean(abs(np.diff(p,axis=0))),np.mean(abs(np.diff(p,axis=1)))]
    return np.array([features(tile) for row in np.array_split(y,3) for tile in np.array_split(row,3,axis=1)])

def mounts(sc,plan):
    from .clearance import cloud
    warnings=[]
    for m in plan['modules'][1:]:
        k=m['id'];items=[b for b in sc['bodies'] if b['module']==k]
        keys={k+'_'+n for n in m['primary']}
        yaw=turn(m['yaw_deg'])
        for row in m.get('series',[]):
            missing=set(k+'_'+n for n in row['members'])-{b['id']for b in items if b['mass'] and not b['joint']}
            if missing:warnings.append([k,'absent independent bodies',len(missing)])
        if m.get('binding') and m['wall'] in WALLS:
            axis=int(m['wall'] in ('front','back'));pos=m['wall'] in ('right','back')
            bodies=[b for b in items if b['id'] in keys] or items
            if bodies:
                points=np.vstack([cloud(b)@np.array(b['R']).T+b['p'] for b in bodies])[:,axis]
                gap=float(sc['room'][axis]-max(points) if pos else min(points))
                if gap>m['wall_gap']+(.06 if m['binding']=='against' else .023) or gap<-.03:
                    warnings.append([k,'check rear gap metres',round(gap,4),m['wall']])
        for b in items:
            j=b.get('joint')
            if not j:continue
            if m.get('binding') and j['parent']in keys and m['size'][1]>.18:
                ref=np.asarray(m['origin'])+np.r_[plan['placement_fit']['offsets'].get(k,[0.,0.]),0.]
                center=(np.asarray(b['p'])-ref)@yaw
                if center[1]>.2*m['size'][1]:
                    warnings.append([k,b['id'],'check operating side: pivot toward rear'])
            # Access hardware must have at least one path of touching parts to the carrier.
            boxes=[]
            for shape in b['vis']:
                if not all(q in shape for q in ('s','R','c')):continue
                r=abs(np.array(shape['R']))@np.asarray(shape['s'])*.5
                boxes.append((shape['c']-r,shape['c']+r))
            if 1<len(boxes)<=180:
                lo,hi=np.array(boxes).transpose(1,0,2)
                gap=np.maximum(lo[:,None,:]-hi[None,:,:],lo[None,:,:]-hi[:,None,:])
                links=np.all(gap<.005,axis=2)
                reach=np.zeros(len(lo),bool);reach[np.argmax(np.prod(hi-lo,axis=1))]=True
                for _ in range(len(lo)):
                    add=links[reach].any(0)
                    if (add==reach).all():break
                    reach=add
                if not reach.all():
                    warnings.append([k,b['id'],'check separated accessory bounds',int((~reach).sum())])
    return warnings

def brief(work,root,sc):
    from .spatial import INSPECT
    from .alignment import measure
    from .common import read
    plan=work.plan
    rows=[]
    for r in measure(plan,sc):
        if r['part']!='primary':continue
        actual=r['actual']
        if actual is None or max(abs(np.subtract(actual,r['goal'])))>70:
            rows.append([r['module'],r['goal'],actual])
    tone=tonal(root/'reference.png',plan['aspect'])-tonal(work.photo,plan['aspect'])
    warnings=mounts(sc,plan)
    data=dict(bounds=rows,attachment_checks=warnings,tone_delta=tone.round(1).tolist())
    dump(root/'relation_review.json',data)
    return INSPECT+'\nAdvisory measurements. Bounds [id,goal,actual] full frame 0..1000. Check actual images for occlusions before reporting. Attachment hints can be intentional. Tone deltas render minus input by 3x3 tiles top-left first: shadow, median, highlight, vertical and horizontal texture energy (8-bit). '+encode(dict(bounds=rows[:8],mounts=warnings[:8],tone=data['tone_delta']))
