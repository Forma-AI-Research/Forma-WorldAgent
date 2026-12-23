"""Small, evidence-based corrections to existing suspended linear lights.

No geometry is generated. A match must be supported independently by a bright
line in the photograph, a line in the matching render, an emitter oriented
across the upper volume and a physically isolated mount with contacts.
"""
import numpy as np
from .common import encode,sha_bytes
from .optics import project

UP=np.array([0.,0.,1.])

def spin(angle):
    a=np.deg2rad(angle);c,s=np.cos(a),np.sin(a)
    return np.array([[c,-s,0.],[s,c,0.],[0.,0.,1.]])

def local_extents(body,primitive,center,axes):
    """Interval in the frame of the source, independent of object names."""
    B=np.asarray(body['R']);r=B.T@axes
    offset=(np.asarray(body['p'])-center)@axes
    if 'pts' in primitive or 'verts' in primitive:
        pts=np.asarray(primitive.get('pts',primitive.get('verts')))@r+offset
        radius=primitive.get('r',0.)
        return pts.min(0)-radius,pts.max(0)+radius
    c=np.asarray(primitive['c'])@r+offset
    h=abs(r.T@primitive['R'])@np.asarray(primitive['s'])*.5
    return c-h,c+h

def fingerprint(b):
    return sha_bytes(encode([b[k] for k in ('id','p','R','shapes','vis')]).encode())

def rails(sc):
    """Select plausible, static horizontal luminaire faces above the camera."""
    materials={m['name'] for m in sc['palette'] if m['kind']=='light'}
    floor=max(sc['camera']['p'][2]+.3,.64*sc['room'][2])
    for body in sc['bodies']:
        if body['module']!='shell' or body['mass'] or body.get('joint'):continue
        b=np.asarray(body['R'])
        for i,v in enumerate(body['vis']):
            if v['t']!='box' or v['mat'] not in materials:continue
            r=b@v['R']
            z=int(np.argmax(abs(r[2])))
            i0=int(np.argmax(v['s']))
            if i0==z or abs(r[2,z])<.99999:continue
            x=r[:,i0];side=np.cross(UP,x);x=np.cross(side,UP);x/=np.linalg.norm(x)
            c=b@v['c']+body['p'];length,width=v['s'][i0],v['s'][3-z-i0]
            if c[2]<=floor or length<max(9*width,.4) or v['s'][z]>.20:continue
            yield body,i,c,np.column_stack((x,np.cross(UP,x),UP)),length,width

def inclination(line):
    d=line[1]-line[0]
    return np.degrees(np.arctan2(d[1],d[0]))

def wrap(degrees):return (degrees+90.)%180.-90.

def match(sc,observed,drawn,c,axis,length):
    """Infer a bounded horizontal correction around a visible physical end."""
    wh=np.array([1.,1./sc['aspect']])
    photo=np.asarray(observed['endpoints'])*wh*.001
    render=np.asarray(drawn['endpoints'])*wh*.001
    ref=inclination(render);delta=wrap(inclination(photo)-ref)
    sizes=[np.linalg.norm(l[1]-l[0]) for l in (render,photo)]
    if not (.100<min(sizes) and max(sizes)<1.42*min(sizes)):return
    if not .35<=abs(delta)<=6:return
    gap=min(np.linalg.norm(photo-v,axis=1).max() for v in (render,render[::-1]))
    if gap>.083:return
    ends=c+np.outer([-.5*length,.5*length],axis)
    def screen(a):return project(sc['camera'],a,wh)
    positions,depth=screen(ends)
    choices=[]
    for i in [0,1]:
        if depth[i]<.25 or np.any(positions[i]<.017) or np.any(positions[i]>wh-.017):continue
        distance=float(np.min(np.linalg.norm(render-positions[i],axis=1)))
        if distance>.036:continue
        base=ends[i];d=ends[1-i]-base
        image,z=screen(np.array([base,base+.12*d]))
        if min(z)<.1:continue
        angle=inclination(image)
        if abs(wrap(angle-ref))>1.8:continue
        changes=np.linspace(-6.,6.,241)
        shifts=np.array([spin(k)@d*.12 for k in changes])
        pts,z=screen(base+shifts)
        diff=pts-positions[i]
        predicted=wrap(np.degrees(np.arctan2(diff[:,1],diff[:,0]))-angle)
        cost=np.where(z>.1,np.abs(predicted-.95*delta),np.inf)
        k=int(np.argmin(cost))
        if cost[k]>.3*abs(delta) or abs(changes[k])<.1:continue
        score=distance+abs(wrap(angle-ref))*.006
        choices.append((score,dict(deg=round(float(changes[k]),4),pivot=base.tolist(),
                           angle_error_deg=round(float(delta),4),predicted_delta_deg=round(float(predicted[k]),4))))
    if choices:return min(choices,key=lambda q:q[0])

def cluster(sc,b,index,c,axes,length,width):
    """Find attached housing, edge trim, cords and the associated proxy."""
    out={};scale=max(.045,.67*width)
    for family in ('shapes','vis'):
        candidates=[]
        for i,part in enumerate(b[family]):
            if part.get('piece'):continue
            lo,hi=local_extents(b,part,c,axes)
            if (lo[0]<-length*.5-scale or hi[0]>length*.5+scale or lo[1]<-scale or hi[1]>scale
                 or lo[2]<-scale or hi[2]>sc['room'][2]-c[2]+.02):continue
            candidates.append((i,lo,hi))
        connected=[q for q in candidates if q[1][2]<.045 and q[2][2]>=-.005 and q[2][0]-q[1][0]>.68*length]
        if not connected:return
        seen={j for j,_,_ in connected}
        for _,a,u in connected:
            for j,lo,hi in candidates:
                if j not in seen and min(np.minimum(hi,u)-np.maximum(a,lo))>-.009:
                    seen.add(j);connected.append((j,lo,hi))
        out[family]=sorted(seen)
        if family=='vis':
            if index not in seen or len(seen)<2:return
            if not any(hi[2]+c[2]>=sc['room'][2]-.05 for _,lo,hi in connected):return
    related=[]
    for i,l in enumerate(sc['lights']):
        rel=(np.asarray(l['p'])-c)@axes
        if abs(rel[0])<.5*length+scale and abs(rel[1])<1.5*scale and -.15<rel[2]<.03:
            related.append(i)
    out['lights']=related
    return out

def diffuser_scale(body,index,group,center,axes,length,width,photo,render):
    """Only trim an overwide emissive insert with a matching solid backplate.

    Keep the housing, suspension, collision shape and the upper mating face.
    A few clipped pixels or a wide diffuse halo do not define the trim width.
    """
    if min(photo.get('samples',0),render.get('samples',0))<34:return 1.
    a,b=photo['core_per_mille'],render['core_per_mille']
    if b<2. or not .36<=a/b<.86:return 1.
    h=float(np.abs(axes[:,2]@body['R']@body['vis'][index]['R'])@body['vis'][index]['s'])
    for i in group['vis']:
        q=body['vis'][i]
        if i==index or q['t']!='box' or q['mat']==body['vis'][index]['mat']:continue
        lo,hi=local_extents(body,q,center,axes)
        if not(-.002<=lo[2]-.5*h<=.005) or hi[2]-lo[2]<.25*h:continue
        if lo[0]>-.45*length or hi[0]<.45*length or min(-lo[1],hi[1])<.36*width:continue
        return round(float(np.clip(.1+.9*a/b,.55,1.)),6)
    return 1.

def narrow(primitive,b,ratio):
    """Scale the two short dimensions entirely inside the old insert."""
    R=np.asarray(b['R'])@primitive['R']
    up=int(np.argmax(abs(R[2])));long=int(np.argmax(primitive['s']))
    sizes=np.asarray(primitive['s'])
    new=sizes*float(ratio);new[long]=sizes[long]
    d=np.asarray(primitive['R'])[:,up]*np.sign(R[2,up])*(sizes[up]-new[up])*.5
    return dict(primitive,c=(d+primitive['c']).tolist(),s=new.tolist())

def change(sc,b,group,angle,pivot,index=None,ratio=1.):
    """Return an isolated revision. The authored dictionaries are immutable."""
    R=spin(angle);B=np.asarray(b['R']);origin=np.asarray(b['p'])
    pivot=np.asarray(pivot);base=B.T@(pivot-origin);A=B.T@R@B
    def moved(part):
        out=dict(part)
        for key in ('pts','verts'):
            if key in part:
                if not (np.allclose(part['c'],0.) and np.allclose(part['R'],np.eye(3))):return
                out[key]=((np.asarray(part[key])-base)@A.T+base).tolist()
                return out
        out.update(c=(A@(np.asarray(part['c'])-base)+base).tolist(),R=(A@part['R']).tolist())
        return out
    data=dict(b)
    for kind in ['vis','shapes']:
        data[kind]=list(b[kind])
        for j in group[kind]:
            part=b[kind][j]
            if kind=='vis' and j==index and .55<=ratio<1.:
                part=narrow(part,b,ratio)
            new=moved(part)
            if new is None:return
            lo,hi=local_extents(b,new,np.zeros(3),np.eye(3))
            if np.any(lo[:2]<-.001) or np.any(hi[:2]>np.asarray(sc['room'][:2])+.001):return
            data[kind][j]=new
    lights=list(sc['lights'])
    for j in group['lights']:
        l=dict(lights[j]);lights[j]=l
        for k in ['p','target']:
            l[k]=(R@(np.asarray(l[k])-pivot)+pivot).tolist()
    return dict(sc,bodies=[data if q is b else q for q in sc['bodies']],lights=lights)

def touching(sc,b,group):
    """Contact set against the rest of this static shell, including ceiling services."""
    import fcl
    from .geometry import triangulate
    palette={m['name']:m for m in sc['palette']}
    def solid(parts):
        vs=[];fs=[];offset=0
        for _,v,f,*_ in triangulate(dict(b,vis=parts),palette,lambda _:None):
            vs.append(v);fs.append(f+offset);offset+=len(v)
        if not vs:return
        v=np.vstack(vs).astype(float);f=np.vstack(fs).astype(np.int32)
        m=fcl.BVHModel();m.beginModel(len(f),len(v));m.addSubModel(v,f);m.endModel()
        return fcl.CollisionObject(m)
    fixture=solid([b['vis'][j] for j in group['vis']]);result=set()
    if fixture is None:return
    bounds=[local_extents(b,b['vis'][j],np.zeros(3),np.eye(3)) for j in group['vis']]
    a=np.min([q[0] for q in bounds],axis=0);z=np.max([q[1] for q in bounds],axis=0)
    for j,q in enumerate(b['vis']):
        if j in group['vis'] or q.get('t')=='text':continue
        lo,hi=local_extents(b,q,np.zeros(3),np.eye(3))
        if (np.minimum(z,hi)-np.maximum(a,lo)).min()<0:continue
        other=solid([q])
        if other and fcl.collide(fixture,other,fcl.CollisionRequest(),fcl.CollisionResult()):result.add(j)
    return result

def propose(sc,observations):
    """At most one unambiguous match per correction, with no new static clash."""
    choices=[]
    for b,i,c,axes,length,width in rails(sc):
        for rid,target in enumerate(observations.get('render',[])):
            for sid,source in enumerate(observations.get('photo',[])):
                matched=match(sc,source,target,c,axes[:,0],length)
                if matched:
                    score,measure=matched
                    choices.append((score,rid,sid,b,i,c,axes,length,width,measure))
    if not choices:return
    choices.sort(key=lambda x:x[0])
    score,rid,sid,b,i,c,axes,length,width,measure=choices[0]
    if any((a==rid or d==sid) and s<score+.015 for s,a,d,*_ in choices[1:]):return
    group=cluster(sc,b,i,c,axes,length,width)
    if not group:return
    ratio=diffuser_scale(b,i,group,c,axes,length,width,observations['photo'][sid],observations['render'][rid])
    adjusted=change(sc,b,group,measure['deg'],measure['pivot'],i,ratio)
    if adjusted is None:return
    target=next(q for q in adjusted['bodies'] if q['id']==b['id'])
    old=touching(sc,b,group)
    new=touching(adjusted,target,group)
    if old is None or new is None or not new.issubset(old):return
    return dict(body=b['id'],source=fingerprint(b),index=i,group=group,diffuser_scale=ratio,**measure,
                camera=sc['camera'],room=sc['room'],lights=[sc['lights'][j]['name'] for j in group['lights']],
                initial_neighbours=sorted(old),final_neighbours=sorted(new),
                match=dict(photo=observations['photo'][sid],render=observations['render'][rid]))

def apply(sc,fit):
    if not fit or sc['camera']!=fit['camera'] or sc['room']!=fit['room']:return sc
    if not 0.<abs(fit['deg'])<=6.:return sc
    body=next((b for b in sc['bodies'] if b['id']==fit['body']),None)
    if not body or fingerprint(body)!=fit['source']:return sc
    group=fit['group']
    if any(j>=len(sc['lights']) for j in group['lights']):return sc
    if [sc['lights'][j]['name'] for j in group['lights']]!=fit['lights']:return sc
    updated=change(sc,body,group,fit['deg'],fit['pivot'],fit['index'],fit.get('diffuser_scale',1.))
    if not updated:return sc
    updated['emitter_registration']=sha_bytes(encode(fit).encode())
    return updated
