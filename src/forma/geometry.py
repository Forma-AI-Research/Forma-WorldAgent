"""Metric surface tessellation. Returns vertices, triangles, UVs and normals in body space."""
import math
import numpy as np
from functools import lru_cache
from math import pi,sin,cos

def unit(x):return x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-12)
@lru_cache(maxsize=500)
def strip(nx,ny,flip=False):
    i,j=np.indices((ny-1,nx-1))
    a=(i*nx+j).ravel()
    f=np.stack([np.stack([a,a+1,a+nx+1],1),np.stack([a,a+nx+1,a+nx],1)],1).reshape(-1,3)
    return f[:,::-1] if flip else f
def merge(seq):
    vv=[];ff=[];uu=[];nn=[];idx=0
    for v,f,u,n in seq:
        vv.append(v);ff.append(f+idx);uu.append(u);nn.append(n);idx+=len(v)
    return np.vstack(vv),np.vstack(ff),np.vstack(uu),np.vstack(nn)
def corner_normal(v,f):
    n=np.zeros_like(v,dtype=float)
    a,b,c=np.moveaxis(v[f],1,0)
    surf=unit(np.cross(b-a,c-a))
    for k in range(3):np.add.at(n,f[:,k],surf)
    return unit(n)
@lru_cache(maxsize=1800)
def rounded(dims,r,grain):
    h=np.array(dims,float)/2
    r=min(r,.495*min(dims))
    steps=2 if r<=.003 else (3 if r<=.013 else 5)
    def coords(k):
        if r<1e-6:return [-h[k],h[k]]
        s=h[k]-r+np.tan(np.linspace(0,pi/4,steps+1))*r
        return np.r_[-s[::-1],s]
    parts=[]
    for k in range(3):
        a,b=(k+1)%3,(k+2)%3
        # U runs along long boards. Keep co-planar planks and tiles aligned.
        ua={'x':0,'y':1,'z':2}.get(grain)
        if ua is None:ua=a if h[a]>=h[b] else b
        ua=ua if ua in (a,b) else a
        ub=a+b-ua
        U,V=np.meshgrid(coords(a),coords(b))
        for sign in (-1,1):
            p=np.empty((U.size,3));p[:,k]=sign*h[k];p[:,a]=U.ravel();p[:,b]=V.ravel()
            if r>=1e-6:
                q=np.clip(p,-h+r,h-r)
                n=unit(p-q)
                p=q+n*r
            else:
                n=np.zeros_like(p);n[:,k]=sign
            parts.append((p,strip(U.shape[1],U.shape[0],sign<0),p[:,[ua,ub]],n))
    return merge(parts)

@lru_cache(maxsize=1000)
def cylinder(radius,h,b,n):
    theta=np.linspace(0,2*pi,n+1)
    e=np.stack([np.cos(theta),np.sin(theta),theta*0],1)
    z=np.array([0.,0.,1.])
    rows=[]
    if b>1e-7:
        for a in np.linspace(-pi/2,0,4):rows.append((radius-b+b*cos(a),-h/2+b+b*sin(a),a))
        for a in np.linspace(0,pi/2,4):rows.append((radius-b+b*cos(a),h/2-b+b*sin(a),a))
    else:rows=[(radius,-h/2,0),(radius,h/2,0)]
    p=np.vstack([e*r+z*t for r,t,a in rows])
    norm=np.vstack([e*cos(a)+z*sin(a) for r,t,a in rows])
    uv=np.column_stack((np.tile(theta*radius,len(rows)),p[:,2]))
    parts=[(p,strip(n+1,len(rows)),uv,norm)]
    ix=np.arange(n)
    for s in [-1,1]:
        v=np.vstack((e[:-1]*(radius-b),[0,0,0]))+z*h*s/2
        faces=np.stack((ix,(ix+1)%n,ix*0+n),1)
        parts.append((v,faces[:,::s],v[:,:2],np.tile(z*s,(n+1,1))))
    return merge(parts)
def sphere(s):
    r=np.array(s)*.5
    width,height=(13,9) if max(s)<.032 else ((21,13) if max(s)<.105 else (33,19))
    a,b=np.meshgrid(np.linspace(0,2*pi,width),np.linspace(-pi/2,pi/2,height))
    v=np.stack((np.cos(b)*np.cos(a),np.cos(b)*np.sin(a),np.sin(b)),axis=2).reshape(-1,3)*r
    return v,strip(width,height),np.stack((a.ravel()*r[0],b.ravel()*r[2]),1),unit(v/(r*r))
def torus(r,t):
    a,b=np.meshgrid(np.linspace(0,2*pi,41),np.linspace(0,2*pi,13))
    n=np.stack((np.cos(b)*np.cos(a),np.cos(b)*np.sin(a),np.sin(b)),axis=2).reshape(-1,3)
    v=n*t+np.stack((r*np.cos(a),r*np.sin(a),a*0),axis=2).reshape(-1,3)
    return v,strip(41,13),np.stack((a.ravel()*r,b.ravel()*t),1),n
def swept(pts,r,closed=False,smooth=True):
    p=np.asarray(pts,float)
    if closed and np.linalg.norm(p[0]-p[-1])>1e-6:p=np.vstack((p,p[0]))
    p=p[np.r_[True,np.linalg.norm(np.diff(p,axis=0),axis=1)>1e-6]]
    if len(p)<2:raise ValueError('tube needs distinct points')
    if smooth and len(p)>=3:
        a=np.vstack([p[-2] if closed else 2*p[0]-p[1],p[:-2]])
        d=np.vstack([p[2:],p[1] if closed else 2*p[-1]-p[-2]])
        b=p[:-1];c=p[1:]
        # Shape-preserving cubic Hermite tangents. A cable rising off the
        # support plane must not dip underneath it on the preceding span.
        def slope(x,y):
            # Harmonic means preserve plateaus, reversals and monotonicity.
            return np.divide(2*x*y,x+y,out=np.zeros_like(x),where=(x*y>0))
        v=slope(b-a,c-b);w=slope(c-b,d-c)
        co=[b,v,3*(c-b)-2*v-w,2*(b-c)+v+w]
        # Densely sampled fine piping is already a curve. Limit resampling
        # to segments with visible curvature, keeping all input vertices.
        spans=np.linalg.norm(c-b,axis=1)
        deviation=np.maximum(np.linalg.norm(a-2*b+c,axis=1),np.linalg.norm(b-2*c+d,axis=1))
        steps=np.clip(np.ceil(np.sqrt(deviation/max(.0024,1.1*r))),1,5).astype(int)
        steps=np.where((r<.0015)&(spans<.019),1,steps)
        if len(p)<=8 or r>=.004:steps[:]=5
        owners=np.repeat(np.arange(len(c)),steps)
        t=((np.arange(len(owners))-np.repeat(np.cumsum(steps)-steps,steps))/steps[owners])[:,None]
        co=[cc[owners] for cc in co]
        p=np.vstack([sum(m*t**i for i,m in enumerate(co)),p[-1]])
    tangent=np.gradient(p,axis=0)
    if closed:tangent[0]=tangent[-1]=p[1]-p[-2]
    tangent=unit(tangent)
    x=np.eye(3)[np.argmin(abs(tangent[0]))]
    axes=[]
    for v in tangent:
        x=x-np.dot(x,v)*v
        if np.linalg.norm(x)<1e-8:x=np.cross(v,np.eye(3)[np.argmin(abs(v))])
        x=unit(x);axes.append(x)
    X=np.array(axes);Y=np.cross(tangent,X)
    a=np.linspace(0,2*pi,7 if r<.002 else 11)
    n=(np.cos(a)[None,:,None]*X[:,None,:]+np.sin(a)[None,:,None]*Y[:,None,:]).reshape(-1,3)
    ll=np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]
    return np.repeat(p,len(a),0)+n*r,strip(len(a),len(p)),np.column_stack((np.tile(a*r,len(p)),np.repeat(ll,len(a)))),n
def custom(v,f,smooth):
    v=np.array(v,float)
    tr=np.array([[face[0],face[j],face[j+1]] for face in f for j in range(1,len(face)-1)])
    if not smooth:
        v=v[tr].reshape(-1,3);tr=np.arange(len(v)).reshape(-1,3)
    order=np.argsort(-np.ptp(v,axis=0))[:2]
    return v,tr,v[:,order],corner_normal(v,tr)

@lru_cache(maxsize=24)
def arc_samples(exponent,segments,halves):
    """Equal length samples along a unit superellipse, including quadrant ends.

    Uniform angle samples miss most of the broad face when the exponent is
    small. Measure just one quadrant and reflect it to close the seam.
    """
    t=np.linspace(0.,pi/2,16385)
    arc=np.stack((np.cos(t),np.sin(t)),1)
    arc[-1,0]=0.
    xy=np.maximum(arc,0.)**exponent
    s=np.r_[0.,np.linalg.norm(np.diff(xy,axis=0),axis=1).cumsum()]
    q=np.interp(np.linspace(0.,s[-1],segments+1),s,t)
    if halves:return np.r_[-q[:0:-1],q]
    return np.r_[q,pi-q[-2::-1],pi+q[1:],2*pi-q[-2::-1]]

def tension(u,v,phase):
    # Oblique shallow folds anchored at the stretched perimeter, decaying
    # into the face. Alternate the slopes and spacing on opposing edges.
    t=1.-abs(v)
    a=phase+np.sign(v)*1.6+u*3.1
    q=29*u+2.1*np.sin(5*u+phase)+phase+t*(5+7*np.sin(a))
    ridge=np.maximum(np.cos(q),0.)**3
    side=np.maximum(np.cos(1.75*q+2.9*v),0.)**4
    return np.exp(-((t-.107)/.19)**2)*(.78+.22*np.sin(a))*(.25-ridge-.42*side)

def cushion(s,style,phase=0.):
    # Smooth closed superellipsoid with pressed edge, tension folds and stitched welt.
    h=np.array(s)*.5;up=int(h.argmin());i,j=(up+1)%3,(up+2)%3
    pad=style in ('seat','pad','mattress','back','flat','bolster')
    exp=.595 if style=='puffed' else (.38 if style=='bolster' else (.31 if pad else .47))
    hem=.27 if pad else .365
    a,b=np.meshgrid(arc_samples(hem,44,False),arc_samples(exp,32,True))
    def power(q,e=exp):
        return np.sign(q)*np.where(abs(q)<1e-12,0,abs(q)**e)
    def surface(a,b):
        c=power(np.cos(b))
        u=c*power(np.cos(a),.27 if pad else .365);v=c*power(np.sin(a),.27 if pad else .365)
        z=power(np.sin(b))
        edge=np.maximum(abs(u),abs(v))
        wrinkle=(np.sin(33*u+6*v+3*np.sin(4*v))+.36*np.cos(48*v-12*u)+.71*np.sin(58*v+4*u))
        dent=np.exp(-((edge-.78)/.18)**2)*(.006 if pad else .026)*wrinkle
        z*=1-dent-(.034 if pad else .091)*np.exp(-((u*.82)**2+v*v)*4.9)
        z+= (.008 if pad else .055)*np.cos(5.2*u-2*v)*np.cos(4*v+1.8*u)
        if style in ('bolster','puffed'):
            # Shallow creases run inward from the sewn edge. Keep the box
            # envelope fixed so silhouettes and collision support agree.
            folds=np.cos(51*u+11*v+3*np.sin(4*v))+.4*np.sin(79*v+13*u)
            ring=np.exp(-((edge-.90)/.11)**2)
            z+=ring*folds*(.019 if style=='bolster' else .034)
            if style=='bolster':
                z=.644*z+.346*u+.036*np.sin(6*v+u)
            else:
                z+=.082*np.cos(3*u-2*v)*np.sin(5*v+u)
                z-=.043*np.cos(23*u+8*v)*np.exp(-((abs(u)-.73)/.21)**2)
                z-=.085*np.exp(-((u-.44)**2+v*v)*8)
                u*=1-.018*np.cos(11*v+u)
                v*=1-.025*np.sin(5*u+v)
        xu=tension(v,u,phase)
        yv=tension(u,v,phase+2.2)
        amp=.036 if style in ('back','mattress','bolster') else (.014 if pad else .080)
        weight=np.clip(abs(z)*2.3,0.,1.)
        z+=np.sign(z)*weight*(xu+yv)*amp
        u*=1+xu*amp*.16
        v*=1+yv*amp*.18
        pinch=(.003 if pad else .011)*np.exp(-(np.sin(b)/.16)**2)
        out=np.empty((a.size,3))
        out[:,i]=u.ravel()*(1-pinch.ravel())*h[i]
        out[:,j]=v.ravel()*(1-pinch.ravel())*h[j]
        out[:,up]=z.ravel()*h[up]
        return out
    v=surface(a,b)
    scale=np.minimum(1.,h/np.maximum(np.max(abs(v),axis=0),1.e-12))
    v*=scale
    faces=strip(a.shape[1],a.shape[0])
    n=corner_normal(v,faces).reshape(a.shape+(3,))
    n[:,0]=n[:,-1]=unit(n[:,0]+n[:,-1])
    n[0]=0;n[-1]=0;n[0,:,up]=-1;n[-1,:,up]=1
    uv=v[:,[i,j]]+v[:,[up]]*.11
    theta=arc_samples(hem,54,False)
    seam=surface(theta,theta*0)*scale
    r=min(.00185,.035*min(h))
    # Preserve the seam inside the same contact envelope as the cushion.
    seam=np.clip(seam,-h+r+.00025,h-r-.00025)
    v=np.clip(v,-h,h)
    return (v,faces,uv,n.reshape(-1,3)),swept(seam,r,True,False)
def triangulate(body,palette,letters):
    batches={}
    for ix,o in enumerate(body['vis']):
        t=o['t'];s=o['s']
        def add(mat,data):
            v,f,uv,n=data
            R=np.array(o['R'])
            world=v@R.T+o['c']
            sizes=palette[mat]['scale']
            joint=palette[mat].get('registered_seam')
            if t=='box' and joint and palette[mat]['kind']=='seamed':
                # Use the same physical axes across aligned sheets. Project on
                # the floor plane only when a measured joint was registered.
                xy=(world@np.asarray(body['R']).T+body['p'])[:,:2]
                axis=joint['axis']
                uv=np.column_stack((xy[:,axis]-joint['offset_m'],xy[:,1-axis]))
            elif t=='box' and palette[mat]['kind']=='marble':
                # Keep the mineral field in the slab's local coordinates.
                # Reordering unrelated geometry should not move a vein.
                uv=uv+np.array([.46,.49])*sizes
            elif t=='box' and palette[mat]['kind'] in ('planks','tile'):
                uv=uv+np.array(o['c'])[:2]
            elif palette[mat]['kind'] not in ('tile','planks','screen','light'):
                uv=uv+np.array([.184*ix,.499*ix])
            u=uv/sizes
            valid=(np.linalg.norm(np.cross(v[f[:,1]]-v[f[:,0]],v[f[:,2]]-v[f[:,0]]),axis=1)>1e-13)
            f=f[valid]
            if len(f)==0:return
            if not all(np.isfinite(w).all() for w in (world,u,n)):raise ValueError('non-finite geometry')
            batches.setdefault(mat,[]).append((world,f,u,n@R.T))
        if t=='box':data=rounded(tuple(s),o['r'],o['grain'])
        elif t=='cyl':data=cylinder(s[0]/2,s[2],o['r'],o['n'])
        elif t=='mesh':data=custom(o['verts'],o['faces'],o['smooth'])
        elif t=='ball':data=sphere(s)
        elif t=='ring':data=torus(o['r'],o['tube'])
        elif t=='tube':data=swept(o['pts'],o['r'],o['closed'],o['smooth'])
        elif t=='soft':
            phase=(sum((i+1)*ord(c) for i,c in enumerate(body['id']))+ix*19)%509/81.
            data,seam=cushion(s,o['style'],phase);add(o['seam'],seam)
        elif t=='text':
            data=letters(o)
            if data is None:continue
        else:raise ValueError(t)
        add(o['mat'],data)
    for name,parts in batches.items():
        v,f,u,n=merge(parts)
        yield name,v.astype('f'),f.astype('i'),u.astype('f'),n.astype('f')
