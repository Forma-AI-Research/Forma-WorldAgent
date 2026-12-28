"""Screen-space light observations. No input pixels are stored in the scene."""
import cv2
import numpy as np
from .enclosure import panels

def overhead_band(sc):
    """Find a visible overhead zone extending below the structural ceiling.

    A roof finish may wrap down the walls around a recess or upper service
    volume. Require continuation on more than one side, not one paint stripe.
    """
    shell=[b for b in sc['bodies'] if b['module']=='shell']
    room=sc['room']
    W,D,H=room
    caps={name for (a,b,c,d),name in panels(shell,'ceiling',room,'vis')
          if name and (c-a)*(d-b)>.28*W*D}
    if not caps:return
    edges=[]
    for side,width in [('left',D),('right',D),('front',W),('back',W)]:
        wall=list(panels(shell,side,room,'vis'))
        for (a,z,c,top),name in wall:
            if name not in caps or top<H-.02 or z<=max(.43*H,sc['camera']['p'][2]):continue
            if c-a<.4*width:continue
            if any(other!=name and abs(d-z)<=.04 and min(c,r)-max(a,l)>.25*width
                   for (l,_,r,d),other in wall):
                edges.append((z,side))
    for z,side in sorted(edges):
        matches=[u for u,s in edges if s!=side and abs(u-z)<.03*H]
        if matches:return float(np.median([z,*matches]))

def overhead_emitters(sc,points,wall_dist,recess=0.):
    """Identify the visible parts of suspended luminaires by their surfaces.

    A line of light may lie below the nominal ceiling. Only count hits close
    to actual horizontal emitter faces in the upper free volume. This does
    not convert a vertical window, a low shelf or a bright wall to ceiling.
    """
    points=np.asarray(points,dtype=float)
    marked=np.zeros(len(points),bool)
    h=float(sc['room'][2])
    top=h-max(0.,float(recess))
    lower=max(float(sc['camera']['p'][2])+.20,.70*top)
    emitters={m['name'] for m in sc.get('palette',[]) if m.get('kind')=='light'}
    if not emitters:return marked
    free=(np.asarray(wall_dist)>.04)&(points[:,2]>lower)
    if not np.any(free):return marked
    for b in sc['bodies']:
        if b['module']!='shell':continue
        rot=np.asarray(b['R']);origin=np.asarray(b['p'])
        for v in b['vis']:
            if v.get('mat') not in emitters or v['t']!='box':continue
            axes=rot@np.asarray(v['R']);length=np.asarray(v['s'])
            short=int(np.argmin(length))
            if abs(axes[2,short])<.8:continue
            center=origin+rot@np.asarray(v['c'])
            half=length*.5
            pad=min(.022,float(np.partition(length,1)[1])*.30)
            aabb=abs(axes)@(half+pad)
            if center[2]+aabb[2]<lower:continue
            indices=np.flatnonzero(free&~marked&(np.abs(points[:,2]-center[2])<=aabb[2]))
            local=(points[indices]-center)@axes
            marked[indices]|=np.all(np.abs(local)<=half+pad,axis=1)
    return marked

def core_profile(rgb,line):
    """Measure the clipped luminous core away from both ends.

    Sample transverse cuts at subpixel spacing. A bright reflection or a
    gradient without a distinct core on a darker surround gives no size cue.
    """
    h,w=rgb.shape[:2]
    span=np.asarray(line['endpoints'],float)*[w,h]/1000.
    d=span[1]-span[0];length=float(np.linalg.norm(d))
    if length<.10*max(h,w):return
    u=d/length;v=np.array([-u[1],u[0]])
    x=np.linspace(.16,.84,61)
    radius=max(8.,.025*max(h,w))
    off=np.linspace(-radius,radius,161)
    points=span[0]+x[:,None,None]*d+off[None,:,None]*v
    luminance=cv2.cvtColor(np.asarray(rgb,dtype=np.float32),cv2.COLOR_RGB2GRAY)
    levels=cv2.remap(luminance,points[:,:,0].astype('f'),points[:,:,1].astype('f'),
                     cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT,borderValue=-1.)
    samples=[]
    for t,row in zip(x,levels):
        core=np.flatnonzero(row>=245.)
        if not len(core):continue
        i,j=int(core[0]),int(core[-1])
        if i==0 or j==len(row)-1 or j-i+1!=len(core):continue
        if min(row[i-1],row[j+1])<0 or i+4>j:continue
        if not all(np.any((a>=0)&(a<175)) for a in (row[:i],row[j+1:])):continue
        left=np.interp(245.,row[i-1:i+1],off[i-1:i+1])
        right=np.interp(245.,row[j:j+2][::-1],off[j:j+2][::-1])
        if not 1.2<=right-left<=.032*max(h,w):continue
        samples.append([t,(left+right)*.5,right-left])
    if len(samples)<36:return
    t,y,width=np.array(samples).T
    if np.ptp(t)<.47:return
    fit=np.polyfit(t,y,1);res=y-np.polyval(fit,t)
    mask=abs(res-np.median(res))<max(1.,.2*float(np.median(width)))
    if mask.sum()<34 or np.ptp(t[mask])<.45:return
    sizes=width[mask]
    if np.percentile(sizes,90)>np.percentile(sizes,10)*1.9:return
    fit=np.polyfit(t[mask],y[mask],1)
    refined=span+np.polyval(fit,[0.,1.])[:,None]*v
    return dict(centerline=(refined*[1000/w,1000/h]).round(4).tolist(),
                core_per_mille=round(float(np.median(sizes))*1000/max(h,w),4),
                samples=int(mask.sum()))

def strokes_in_zone(rgb,binary):
    """A fitting error or a hanging wire must not veto an entire light."""
    h,w=binary.shape
    radius=max(1,int(.006*min(h,w)))
    close=cv2.dilate(binary.astype('uint8'),np.ones((2*radius+1,)*2,np.uint8))
    result=[]
    for item in luminous_strokes(rgb):
        ends=np.asarray(item['endpoints'])*[w,h]/1000.
        x,y=np.rint(np.linspace(*ends,33)).astype(int).T
        coverage=np.mean(close[np.clip(y,0,h-1),np.clip(x,0,w-1)])
        if coverage>=.5:
            profile=core_profile(rgb,item)
            if profile:item.update(profile)
            result.append(item)
    return result

def luminous_strokes(rgb):
    """Describe long, bright ridges with a dim surround. A reflection,
    window or a luminaire can explain them. Never invent an emitter."""
    h,w=rgb.shape[:2];unit=max(w,h)
    light=cv2.cvtColor(rgb.astype('f'),cv2.COLOR_RGB2GRAY)
    broad=cv2.GaussianBlur(light,(0,0),max(4.,unit*.013))
    mask=((light>235)&(light-broad>28)).astype('uint8')
    _,labels,stats,_=cv2.connectedComponentsWithStats(mask,connectivity=8)
    found=[]
    for i,(x,y,dx,dy,area) in enumerate(stats[1:],1):
        if max(dx,dy)<unit*.064 or area<unit*.14 or area>h*w*.055:continue
        yy,xx=np.where(labels==i)
        pts=np.c_[xx,yy].astype('f');center=pts.mean(0)
        _,basis=np.linalg.eigh(np.cov(pts.T));u=basis[:,1]
        if (u[0] if abs(u[0])>.5 else u[1])<0:u=-u
        v=np.array([-u[1],u[0]])
        a,b=np.percentile((pts-center)@u,[.5,99.5])
        thickness=max(1.,float(2*np.percentile(np.abs((pts-center)@v),94)))
        if (b-a)<max(6.*thickness,.06*unit) or area<.28*thickness*(b-a):continue
        ends=np.stack((center+u*a,center+u*b))
        # Look for real veiling glare visible beyond the source, on either
        # side. Require a consistent gradient toward a dim background.
        spread=[]
        core=center+np.linspace(a*.7,b*.7,48)[:,None]*u
        for side in [-1,1]:
            offsets=.5*thickness+unit*np.array([.0035,.008,.018,.031])
            samples=core[:,None,:]+v*side*offsets[:,None]
            ij=np.rint(samples).astype(int)
            ok=((ij>=0)&(ij<[w,h])).all((1,2))
            if ok.sum()<16:continue
            levels=light[ij[ok,:,1],ij[ok,:,0]]
            dim=(levels[:,3]<130)&(np.max(levels,axis=1)<221)
            if dim.sum()<12:continue
            near,mid,far,base=np.median(levels[dim],axis=0)
            decay=np.diff(-np.array([near,mid,far,base]))
            # A hard step typically belongs to the fixture. Prefer the
            # clean side of a ridge when the other is attached to its case.
            smooth=bool(near>mid>far and far>=base-2 and near-base>5 and
                        decay.max()<=.79*(near-base))
            if smooth:spread.append(float(near-base))
        record=dict(endpoints=np.clip(ends*[1000/w,1000/h],0,1000).round(1).tolist(),
                    thickness_per_mille=round(thickness*1000/unit,1),
                    surround_falloff_8bit=round(float(min(spread)),2) if spread else 0.)
        found.append((float(b-a),record))
    return [r for _,r in sorted(found,key=lambda pair:-pair[0])[:4]]

def dispersed_after_resize(strength,matched):
    """Account for the lost bright area of a narrower source.

    Applied once, when that geometry edit is created. Use the unadjusted
    value for uncertain measurements and when the existing halo is bright.
    """
    if not matched or strength<=0:return strength
    ratio=matched.get('diffuser_scale',1.)
    if not .55<=ratio<1.:return strength
    pair=matched['match']
    s,r=[pair[k].get('surround_falloff_8bit',0.) for k in ('photo','render')]
    if min(s,r)<5. or s<=r+4:return strength
    return round(float(min(.55,strength/ratio)),5)

def halo_gain(fields,current=0.):
    """Damped, weak camera scatter only when two matched lines support it."""
    row=fields.get('overhead',{})
    spans=row.get('highlight_strokes',{})
    estimates=[]
    for s in spans.get('photo',[]):
        if s['surround_falloff_8bit']<=5:continue
        a=np.array(s['endpoints'])
        direction=a[1]-a[0];length=np.linalg.norm(direction)
        if length<1.e-4:continue
        matches=[]
        for t in spans.get('render',[]):
            b=np.array(t['endpoints'])
            delta=b[1]-b[0]
            if abs(direction@delta)<.955*length*np.linalg.norm(delta):continue
            if min(np.linalg.norm(b-a),np.linalg.norm(b[::-1]-a))>180:continue
            if abs(np.linalg.norm(a[0]-a[1])-np.linalg.norm(b[0]-b[1]))>.44*np.linalg.norm(a[0]-a[1]):continue
            matches.append((np.linalg.norm(a.mean(0)-b.mean(0)),t['surround_falloff_8bit']))
        if matches:estimates.append(s['surround_falloff_8bit']-min(matches)[1])
    if not estimates:return 0.
    error=float(np.median(estimates))
    return round(float(np.clip(current+.0032*np.clip(error,-75.,75.),0.,max(.30,min(.55,current)))),5) if abs(error)>4 else current
