"""Use visible triangles to resolve mistaken projections across image borders.

Never conclude visibility from extrema clipped separately on x and y.
Trial moves are only suggestions for the existing collision-aware packer.
"""
import numpy as np
from .optics import basis,focal
from .focus import body_buffer,rect_bounds
from .common import read
from .structure import projector

def projected(points,cam,w,h):
    B=basis(cam)
    f=focal(cam,w)
    return (points-cam['p'])@B@np.array([[f,0.,0.],[0.,-f,0.],[-.5*w,-.5*h,-1.]])

def visibility(who,ids,bodies,modules):
    h,w=who.shape
    result={}
    for m in modules:
        k=m['id']
        if m.get('mode')=='shell':continue
        main={k+'_'+n for n in m.get('primary',[])}
        parts={'primary':[ids[b['id']] for b in bodies if b['module']==k and (not main or b['root'] in main)]}
        for n in m.get('details',{}):
            parts[n]=[ids[b['id']] for b in bodies if b['root']==k+'_'+n]
        entry={}
        for p,idx in parts.items():
            target=m['box'] if p=='primary' else m['details'][p]
            mask=np.isin(who,idx)
            area=int(mask.sum());size=rect_bounds(mask)
            xy=np.asarray(target)*np.array([w,h,w,h])/1000
            extent=max(1.,float(np.prod(xy[2:]-xy[:2])))
            entry[p]=dict(target=target,pixels=area,coverage=round(area/extent,4),
                     visible=None if size is None else (size*1000/[w,h,w,h]).round(1).tolist())
        result[k]=entry
    return result

def find_shift(plan,m,group,background,room):
    """Fit an occluded assembly against the depth map, including at the near plane."""
    h,w=background.shape
    imgsize=np.array([w,h,w,h])
    uv=np.asarray(m['box'])*imgsize/1000
    size=np.maximum(4,uv[2:]-uv[:2])
    c=plan['camera'];eye=np.asarray(c['p'])
    xyz=np.vstack([g[0] for g in group])
    low,high=xyz.min(0),xyz.max(0)
    if len(xyz)>150000:return None
    # Wall-mounted objects may only move along the wall.
    anchor=m.get('wall') if not m.get('ground') else 'free'
    camera_space=[projected(v,c,w,h) for v,f in group]
    delta_basis=projected(eye+np.eye(3)[:2],c,w,h)
    draw=projector()
    best=(float('inf'),None)
    def cost(d):
        if np.any(low[:2]+d<-.002) or np.any(high[:2]+d>room[:2]+.002):return None
        if (low[2]-.08<=eye[2]<=high[2]+.08 and np.all(eye[:2]>=low[:2]+d-.11)
                and np.all(eye[:2]<=high[:2]+d+.11)):return None
        who=np.zeros((h,w),'i');buf=background.copy()
        offset=d@delta_basis
        for p,(_,f) in zip(camera_space,group):
            P=np.ascontiguousarray(p+offset,dtype='d')
            if np.max(P[:,2])<.1:continue
            draw(len(f),P,f,w,h,1,who,buf)
        mask=(who>0)&(buf>.09)
        rect=rect_bounds(mask)
        if rect is None or mask.sum()<9:return None
        i,j,x,y=np.rint(uv).astype(int)
        inset=mask[max(0,j):y,max(0,i):x].sum()
        if inset<4:return None
        cover=float(inset)/size.prod()
        spill=1-inset/mask.sum()
        residual=np.linalg.norm((rect-uv)/np.tile(size,2))
        return float(residual+spill*3.2+max(0.,.135-cover)*3.+np.linalg.norm(d)*.47)
    # Find a feasible island first, then refine the projected boundary.
    steps=([.075,.022,.006] if m.get('ground') else [.05,.018,.005])
    for n,pitch in enumerate(steps):
        radius=10 if n==0 else 3
        center=best[1] if n else np.zeros(2)
        if center is None:break
        dx=[0] if anchor in ('left','right') else np.arange(-radius,radius+1)
        dy=[0] if anchor in ('back','front') else np.arange(-radius,radius+1)
        for i in dx:
            for j in dy:
                offset=center+pitch*np.array([i,j])
                if abs(offset).max()>.80:continue
                score=cost(offset)
                if score is not None and score<best[0]:best=score,offset
    if best[1] is None or best[0]>2.1:return None
    return dict(delta=best[1].round(5).tolist(),objective=round(best[0],4))

def recover(plan,sc,path):
    """Diagnose before the first metered render, without any model call."""
    width=384;height=max(96,int(round(width/sc['aspect'])))
    who,background,ids=body_buffer(path,sc,(width,height))
    rows=visibility(who,ids,sc['bodies'],plan['modules'])
    fixes={}
    for m in plan['modules'][1:]:
        k=m['id'];entry=rows[k]['primary']
        if entry['pixels'] or not m.get('primary'):continue
        rect=m['box']
        if (rect[2]-rect[0])*(rect[3]-rect[1])<3500:continue
        roots={k+'_'+n for n in m['primary']}
        items={b['id']:b for b in sc['bodies'] if b['root'] in roots}
        group=[]
        with np.load(path/'meshes.npz',allow_pickle=False) as arrays:
            for member in read(path/'meshes.json'):
                if member['body'] not in items:continue
                b=items[member['body']];key=member['key']
                v=arrays[key+'v']@np.array(b['R']).T+b['p']
                group.append((v,np.ascontiguousarray(arrays[key+'f'],dtype='i')))
        if not group:continue
        solution=find_shift(plan,m,group,background,np.asarray(sc['room']))
        if solution:
            offsets=plan['placement_fit']['offsets'].get(k,[0.,0.])
            solution['goal']=np.clip(np.add(offsets,solution['delta']),-.79,.79).round(6).tolist()
            fixes[k]=solution
    return dict(initial=rows,proposals=fixes)
