"""Close inferred room boundaries outside the fitted volume.

Measure in a plane per side. Preserve explicitly surveyed architectural
apertures. Match the largest compatible material by area, irrespective of
author identifiers. No furnishings, textures or camera pixels are introduced.
"""
import numpy as np
from collections import defaultdict
from .assembly import ext

# Normal axis, outward sign, axes in the wall's coordinate chart.
FACES={'left':(0,-1,1,2),'right':(0,1,1,2),'front':(1,-1,0,2),
       'back':(1,1,0,2),'floor':(2,-1,0,1),'ceiling':(2,1,0,1)}

def indoor(context):
    return context.get('classification')=='indoor'

def exceptions(context,side,span):
    openings=[]
    for a in context.get('apertures',[]):
        if a['side']!=side or not a['evidence'].strip():continue
        uv=np.clip(np.asarray(a['uv'],float).reshape(2,2),0,1)
        lo,hi=np.sort(uv,axis=0)
        if np.min(hi-lo)>.004 and np.prod(hi-lo)<.93:
            openings.append((*np.round(lo*span,6),*np.round(hi*span,6)))
    return openings

def panels(bodies,side,room,stream):
    axis,sign,u,v=FACES[side]
    for b in bodies:
        if b['mass']:continue
        for s in b[stream]:
            if stream=='vis' and s['t']!='box':continue
            R=np.asarray(b['R'])@s['R']
            if abs(R).max(axis=0).min()<.999999:continue
            lo,hi=ext(b,s)
            # Ignore baseboards and objects pressed against the inner wall.
            outer=hi[axis]-room[axis] if sign>0 else -lo[axis]
            inner=lo[axis]-room[axis] if sign>0 else -hi[axis]
            if not (-.001<=outer and -.04<=inner<=.085):continue
            if side=='floor' and abs(inner)>.0001:continue
            rect=(max(0.,lo[u]),max(0.,lo[v]),min(room[u],hi[u]),min(room[v],hi[v]))
            if rect[2]-rect[0]>.001 and rect[3]-rect[1]>.001:
                yield rect,s.get('mat')

def difference(span,rectangles):
    """Exact strip partition. Coalesce contiguous strips to avoid panel seams."""
    w,h=span
    edges=sorted({0.,w,*(float(x) for r in rectangles for x in (r[0],r[2]))})
    active={}
    for x,y in zip(edges,edges[1:]):
        if y-x<1e-7:continue
        blocks=sorted((b,d) for a,b,c,d in rectangles if a<y and c>x)
        gaps={}
        z=0.
        for bottom,top in blocks+[(h,h)]:
            if bottom-z>1e-6:
                key=(round(z,7),round(bottom,7))
                gaps[key]=active.pop(key,x)
            z=max(z,top)
        for (a,b),start in active.items():yield (start,a,x,b)
        active=gaps
    for (a,b),start in active.items():yield (start,a,w,b)

def inspect(bodies,room,context):
    result={}
    for side,(_,_,u,v) in FACES.items():
        span=np.asarray([room[u],room[v]])
        allowed=exceptions(context,side,span)
        row=dict(apertures=[list(r) for r in allowed])
        for kind in ('vis','shapes'):
            edges=[r for r,_ in panels(bodies,side,room,kind)]
            gaps=[r for r in difference(span,edges+allowed) if min(r[2]-r[0],r[3]-r[1])>.0005]
            area=sum((x2-x1)*(y2-y1) for x1,y1,x2,y2 in gaps)
            row[kind]=dict(covered=round(float(1.-area/span.prod()),7),gaps=[np.round(r,6).tolist() for r in gaps])
        row['passed']=not (row['vis']['gaps'] or row['shapes']['gaps'])
        result[side]=row
    return dict(required=indoor(context),faces=result,passed=not indoor(context) or all(r['passed'] for r in result.values()))

def complete(data,room,context):
    bodies=data['bodies']
    if not indoor(context):return dict(applied=[],required=False)
    before=inspect(bodies,room,context)
    palette={m['name']:m for m in data['materials'] if m['kind'] not in ('glass','light','mirror','screen','sheer')}
    scores=defaultdict(float)
    for side in FACES:
        for (a,b,c,d),mat in panels(bodies,side,room,'vis'):
            if mat in palette:scores[side,mat]+=(c-a)*(d-b)
    if not palette or not any(not b['mass'] for b in bodies):
        return dict(applied=[],required=True,before=before)
    carrier=max((b for b in bodies if not b['mass']),key=lambda b:len(b['shapes']))
    to_local=np.asarray(carrier['R']).T
    additions=[]
    for side,(axis,sign,u,v) in FACES.items():
        def rank(name):
            related=sum(a for (s,m),a in scores.items() if m==name and s not in ('floor','ceiling'))
            return (scores[side,name],related,palette[name]['kind'] in ('paint','plaster','concrete'))
        material=max(palette,key=rank)
        for kind in ('vis','shapes'):
            for a,b,c,d in before['faces'][side][kind]['gaps']:
                # Coplanar obstructions outside the surveyed apertures are never
                # permitted to intrude into the room or displace the camera.
                size=np.empty(3);size[[u,v,axis]]=[c-a,d-b,.12]
                center=np.empty(3);center[[u,v,axis]]=[(a+c)/2,(b+d)/2,(room[axis] if sign>0 else 0.)+sign*.06]
                local=to_local@(center-carrier['p'])
                shape=dict(c=local.tolist(),s=size.tolist(),R=to_local.tolist())
                if kind=='vis':shape.update(t='box',mat=material,r=0.,grain='auto')
                carrier[kind].append(shape)
                additions.append(dict(side=side,layer=kind,rect_m=[a,b,c,d],material=shape.get('mat')))
    return dict(required=True,before=before,applied=additions,after=inspect(bodies,room,context))
