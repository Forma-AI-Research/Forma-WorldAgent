"""Fit collision proxies to generated textile geometry without editing its appearance.

Select trials from material and pose independently of the fitter. Only replace
proxies when a closed volume or a thin supported surface is directly evidenced.
"""
import numpy as np
from .geometry import triangulate

FIBRES=frozenset(('fabric','linen','velvet','leather','cloth'))

def textile(b,palette):
    """A material cue for trials, not a claim that an object is solid."""
    if not b.get('mass') or b.get('joint') or not b.get('shapes'):return False
    if any(s.get('type')=='wheel' for s in b['shapes']):return False
    vis=[v for v in b['vis'] if v['t']!='text']
    return bool(vis) and all(palette.get(v.get('mat'),{}).get('kind') in FIBRES for v in vis)

def orientation(b):
    """Measure the union in the dominant contact's axes, not an individual slice."""
    shapes=b['shapes']
    frame=np.asarray(max(shapes,key=lambda s:np.prod(s['s']))['R'])
    spans=[]
    for s in shapes:
        c=frame.T@s['c'];half=np.abs(frame.T@s['R'])@np.asarray(s['s'])*.5
        spans.append((c-half,c+half))
    lo,hi=zip(*spans)
    sizes=np.max(hi,axis=0)-np.min(lo,axis=0)
    up=(np.asarray(b['R'])@frame)[2]
    return 'back' if abs(up[int(np.argmin(sizes))])<.65 else 'flat'

def role(b,palette):
    """Only one coherent padded volume or one continuous hand-built skin."""
    if not textile(b,palette):return
    vis=[v for v in b['vis'] if v['t']!='text']
    if any(q.get('piece') for q in [*b['shapes'],*vis]):return
    main=max(b['shapes'],key=lambda s:np.prod(s['s']))
    if any(v['t']=='soft' for v in vis):
        sizes=np.asarray([np.prod(q['s']) for q in b['shapes']])
        if len(sizes)>3 or sizes.max()<.76*sizes.sum() or min(main['s'])<.012:return
    elif (sum(v['t']=='mesh' for v in vis)!=1 or any(v['t'] not in ('mesh','tube') for v in vis)
          or min(main['s'])<.002):return
    return orientation(b)

def closed_skin(f):
    """A connected, oriented, genus-zero manifold. Leave holes and rings intact."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    if len(f)<4:return False
    _,idx=np.unique(f.ravel(),return_inverse=True)
    t=idx.reshape(-1,3).astype(np.int64)
    n=int(t.max())+1
    if len(t)!=2*n-4:return False
    u=t.ravel();w=np.roll(t,-1,axis=1).ravel()
    if np.any(u==w):return False
    forward=u*n+w;reverse=w*n+u
    if len(np.unique(forward))!=len(forward) or not np.array_equal(np.sort(forward),np.sort(reverse)):return False
    graph=coo_matrix((np.ones(len(u),np.uint8),(u,w)),shape=(n,n)).tocsr()
    return connected_components(graph,directed=False,return_labels=False)==1

def supported_skin(v,f,mid,half):
    """Check both sides of a broad thin skin before modelling hanging edges.

    Probe face interiors rather than relying on vertex density. Never replace
    a mostly empty container with a filled box or fill its underside.
    """
    if min(half[:2])<12*half[2]:return
    t=v[f];u=t[:,1]-t[:,0];w=t[:,2]-t[:,0]
    det=u[:,0]*w[:,1]-u[:,1]*w[:,0]
    good=np.abs(det)>1.e-13
    if not good.any():return
    start=t[good,0];u=u[good];w=w[good];det=det[good]
    bottoms=[];tops=[]
    for x in (-.69,0.,.69):
        for y in (-.69,0.,.69):
            a,b=(mid[:2]+half[:2]*[x,y]-start[:,:2]).T
            r=(a*w[:,1]-b*w[:,0])/det;s=(b*u[:,0]-a*u[:,1])/det
            hit=(r>=-1.e-7)&(s>=-1.e-7)&(r+s<=1.+1.e-7)
            z=np.unique(np.round((start[:,2]+r*u[:,2]+s*w[:,2])[hit],7))
            if len(z)!=2 or abs(z[0]-mid[2]+half[2])>.35*half[2] or abs(z[-1]-mid[2]-half[2])>.65*half[2]:return
            bottoms.append(z[0]);tops.append(z[-1])
    return min(bottoms),max(tops)

def edge_boxes(v,skin,frame,main):
    """Fit the top and peripheral folds separately, in the support frame."""
    mid=frame.T@main['c']
    axes=frame.T@main['R']
    if np.min(np.max(np.abs(axes),axis=0))<.99999:return
    half=np.abs(axes)@np.asarray(main['s'])*.5
    lo,hi=v.min(0),v.max(0)
    if lo[2]>=mid[2]-2*half[2] or hi[2]>mid[2]+2*half[2]:return
    if np.any(hi[:2]-lo[:2]>2.55*half[:2]):return
    level=supported_skin(*skin,mid,half)
    if level is None:return
    seat,top=level
    if top-seat<.001:return
    # Intersect real triangle edges with sample planes as well as vertices.
    # A low-poly rectangular skin may only have vertices at the four corners.
    core,idx=skin
    samples=[v]
    if len(core)<128:
        u=core[idx.ravel()];w=core[np.roll(idx,-1,axis=1).ravel()]
        for i in [0,1]:
            for level in mid[i]+half[i]*np.array([-.72,0.,.72]):
                mask=(u[:,i]<level)&(w[:,i]>level)
                if not mask.any():continue
                d=w[mask]-u[mask]
                samples.append(u[mask]+d*((level-u[mask,i])/d[:,i])[:,None])
    sampled=np.concatenate(samples)
    lower=sampled[sampled[:,2]<seat-1.e-5]
    if not len(lower):return
    local=(lower[:,:2]-mid[:2])/half[:2]
    if np.any(np.max(np.abs(local),axis=1)<.9):return
    edges=[];directions=set()
    for i in [0,1]:
        j=1-i
        for side in [-1,1]:
            mask=(side*local[:,i]>.9)&(abs(local[:,j])<.87)
            if not mask.any():continue
            strip=lower[mask]
            if np.ptp(strip[:,j])<1.25*half[j]:return
            a=lo.copy();b=hi.copy();b[2]=seat
            if side>0:a[i]=strip[:,i].min()
            else:b[i]=strip[:,i].max()
            if not .0005<=b[i]-a[i]<.15*half[i]:return
            edges.append((a,b));directions.add((i,side))
    if not any((i,-1) in directions and (i,1) in directions for i in [0,1]):return
    # A partial fold must not gain invisible contact walls on missing sides.
    for i in [0,1]:
        for side in [-1,1]:
            if (i,side) not in directions and np.any((side*local[:,i]>.9)&(abs(local[:,1-i])<.97)):return
    a=lo.copy();a[2]=seat
    return [*edges,(a,hi)]

def layer_boxes(v,f,n):
    """Exact extrema on a horizontal slab occur at vertices or clipped edges."""
    bottom=float(v[:,2].min());top=float(v[:,2].max())
    levels=np.linspace(bottom,top,n+1)
    t=v[f]
    low=t[:,:,2].min(1);high=t[:,:,2].max(1)
    prev=np.empty((0,3))
    slabs=[]
    for i,(a,b) in enumerate(zip(levels[:-1],levels[1:])):
        mask=(v[:,2]>=a)&(v[:,2]<=b)
        active=t[(low<b)&(high>b)]
        u=active.reshape(-1,3);w=active[:,[1,2,0]].reshape(-1,3)
        cross=((u[:,2]<b)&(w[:,2]>b))|((w[:,2]<b)&(u[:,2]>b))
        u=u[cross];d=w[cross]-u
        section=u+d*((b-u[:,2])/d[:,2])[:,None]
        # Handle a triangle with a vertex on a cutting plane on both sides.
        pts=np.vstack((prev,v[mask],section))
        if len(pts):
            lo,hi=pts.min(0),pts.max(0)
            lo[2]=a;hi[2]=b
            if min(hi-lo)<.0005:return []
            slabs.append((lo,hi))
        prev=np.vstack((v[v[:,2]==b],section))
    return slabs

def fit(b,palette):
    """Work before seating and packing, so candidate clearance covers the new hull."""
    if 'padded_contact' in b:return False
    orientation=role(b,palette)
    if not orientation:return False
    main=max(b['shapes'],key=lambda q:np.prod(q['s']))
    B=np.asarray(b['R'],float);Q=B@main['R']
    axis=max(range(3),key=lambda i:main['s'][i]*np.linalg.norm(Q[:2,i])**2)
    x=Q[:,axis].copy();x[2]=0.
    if np.linalg.norm(x)<.1:return False
    x/=np.linalg.norm(x)
    z=np.array([0.,0.,1.])
    frame=B.T@np.column_stack((x,np.cross(z,x),z))
    vs=[];fs=[];offset=0
    nontext=[item for item in b['vis'] if item['t']!='text']
    for _,v,f,*_ in triangulate(dict(b,vis=nontext),palette,lambda _:None):
        if len(f):
            vs.append(v);fs.append(f+offset);offset+=len(v)
    if not vs:return False
    vertices=np.vstack(vs);faces=np.vstack(fs)
    # Retain authored proxies when every rendered point is already supported.
    misses=np.full(len(vertices),np.inf)
    for q in b['shapes']:
        local=(vertices-q['c'])@q['R']
        distance=(np.abs(local)-np.asarray(q['s'])*.5).max(axis=1)
        misses=np.minimum(misses,distance)
    v=vertices@frame
    size=np.ptp(v,axis=0)
    if size.min()<.009:return False
    skin=None
    if not any(vv['t']=='soft' for vv in b['vis']):
        primary=next(vv for vv in b['vis'] if vv['t']=='mesh')
        groups=list(triangulate(dict(b,vis=[primary]),palette,lambda _:None))
        if len(groups)!=1:return False
        _,vv,ff,*_=groups[0]
        # Flat normals may split a shared corner once per triangle. Join only
        # exactly coincident positions for topology, without welding tiny gaps.
        if not closed_skin(ff):
            vv,remap=np.unique(vv,axis=0,return_inverse=True)
            ff=remap.ravel()[ff]
            if not closed_skin(ff):return False
        skin=(vv@frame,ff)
    # A piece of trim cannot justify closing or filling a sparse shell.
    volume=float(np.prod(size));source=float(sum(np.prod(q['s']) for q in b['shapes']))
    if skin is not None:
        core,idx=skin
        tri=(core-.5*(core.max(0)+core.min(0)))[idx]
        normals=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
        flux=np.linalg.norm(normals.sum(0))
        area=np.linalg.norm(normals,axis=1).sum()
        filled=abs(np.einsum('ij,ij->',normals,tri[:,0]))/6
        if flux>.05*area:return False
    else:filled=volume
    meta=dict(orientation=orientation,extent=size.round(7).tolist(),
              # Keep the original application points for perturbation tests.
              # The thickness of one slice is not a substitute for the lever.
              test_center=np.mean([s['c'] for s in b['shapes']],axis=0).tolist(),
              test_height=max(s['s'][2] for s in b['shapes']),
              max_exposed_mm=round(float(max(misses.max(),0.))*1000,4),original=len(b['shapes']))
    folds=edge_boxes(v,skin,frame,main) if skin is not None and orientation=='flat' else None
    if folds:
        meta['overhang']=True
        layers=folds
    else:
        if not .45*source<=volume<=3.6*source:return False
        if filled<volume*(.54 if len(b['shapes'])>1 else .26):return False
        if misses.max()<=.000025:
            b['padded_contact']=dict(meta,layers=0)
            return False
        n=int(np.clip(np.ceil(size[2]/.017),5,14))
        layers=layer_boxes(v,faces,n)
        if len(layers)!=n:return False
    boxes=[]
    for lo,hi in layers:
        boxes.append(dict(c=(frame@((lo+hi)/2)).tolist(),R=frame.tolist(),s=(hi-lo).tolist()))
    b['shapes']=boxes
    b['padded_contact']=dict(meta,layers=len(boxes))
    return True
