"""Image-based metric reconstruction. No assumptions about object categories."""
import math,numpy as np
from scipy.optimize import least_squares
from itertools import combinations,product
from .optics import basis,project,corners,orbit
from .common import require

def clamp(v,a,b):return max(a,min(b,v))

ANGLES=('yaw_deg','down_deg','roll_deg','hfov')
def directions(path,info,initial=None):
    """Estimate a Manhattan frame from lines. For a two-wall photo canonicalize
    the visible turn as the back-left corner with camera facing -X,+Y."""
    import cv2
    cv2.setNumThreads(4)
    frame=cv2.imread(str(path),0)
    h,w=frame.shape
    sz=min(1,1792/max(h,w))
    gray=cv2.resize(frame,None,fx=sz,fy=sz,interpolation=cv2.INTER_AREA)
    lines=cv2.createLineSegmentDetector(0).detect(gray)[0]
    efov=info.get('hfov_35mm')
    if efov and not 32<efov<127:efov=None
    guess=[-38,10,0,efov or 79]
    if initial:guess=[initial[k] for k in ANGLES]
    def cam(x):return {k:float(v) for k,v in zip(ANGLES,x)}
    if lines is None:return dict(camera=cam(guess),support=0)
    seg=lines.reshape(-1,2,2).astype(float)
    seg-=np.array([gray.shape[1],gray.shape[0]])/2
    v=seg[:,1]-seg[:,0];length=np.linalg.norm(v,axis=1)
    mask=np.argsort(-length)[:175];mask=mask[length[mask]>.036*gray.shape[1]]
    if len(mask)<7:return dict(camera=cam(guess),support=0)
    mid=seg[mask].mean(1);normals=v[mask,::-1]*[-1,1]/length[mask,None]
    weights=np.clip(length[mask]/(.135*gray.shape[1]),.28,1.8)
    def err(x):
        B=basis(cam(x))
        f=gray.shape[1]*.5/np.tan(np.radians(x[3])*.5)
        rays=B[None,:,:2]*[f,-f]+mid[:,None,:]*B[None,:,2:3]
        z=np.sum(normals[:,None,:]*rays,axis=-1)/np.maximum(1,np.linalg.norm(rays,axis=-1))
        return np.degrees(np.arcsin(np.clip(z,-1,1)))
    def score(x):
        e=np.abs(err(x)).min(1)
        return float(np.sum(weights*np.exp(-.5*(e/2)**2)))
    az=guess[0]
    candidates=([guess]+[[yaw,t,guess[2],guess[3]] for yaw in np.arange(max(-87,az-46),min(-2,az+48),6)
                            for t in np.arange(-4,36,4)])
    start=max(candidates,key=score)
    lo=np.array([-91,-17,-12,31.]);hi=np.array([1,48,12,126.])
    x=np.clip(start,lo+.01,hi-.01)
    for cutoff in (11.,5.,2.5,1.5):
        e=err(x);roles=abs(e).argmin(1)
        ok=np.where(abs(e).min(1)<cutoff)[0]
        def loss(a):
            y=err(a)[ok,roles[ok]]*weights[ok]
            return np.r_[y,(a-start)/[15.,10.,4.,5. if efov else 17.]]
        x=least_squares(loss,x,bounds=(lo,hi),loss='soft_l1',f_scale=cutoff*.3).x
    return dict(camera=cam(np.round(x,5)),support=int(len(ok)),lines=int(len(mask)),score=round(score(x),3),
                axis_support=np.bincount(roles[ok],minlength=3).tolist())
def turn(yaw):
    a=math.radians(yaw);c=math.cos(a);s=math.sin(a)
    return np.array([[c,-s,0.],[s,c,0.],[0,0,1.]])
def image_units(values):
    """Convert a fractional photo measurement to the chart's 0..1000 scale.
    Local 3D coordinates, lengths and aperture UVs never use this conversion.
    An isolated integer corner pixel is ambiguous and is left untouched.
    """
    if 0<=min(values) and max(values)<=1 and (len(values)==4 or
            any(0<t<1 for t in values)):
        return [round(float(t)*1000,6) for t in values]
    return list(values)

def image_marks(marks):
    return [dict(m,pixel=image_units(m['pixel'])) for m in marks]

def box_clip(b):
    x,y,r,s=image_units(b)
    x,r=sorted((clamp(x,0,982),clamp(r,18,1000)))
    y,s=sorted((clamp(y,0,982),clamp(s,18,1000)))
    return [x,y,max(r,x+12),max(s,y+12)]
def unproject(cam,uv,aspect,z):
    f=.5/math.tan(math.radians(cam['hfov']*.5))
    unit=basis(cam)@np.array([uv[0]*.001-.5,(.5-uv[1]*.001)/aspect,-f])
    if abs(unit[2])<.001:return None
    r=(z-cam['p'][2])/unit[2]
    return (cam['p']+unit*r)[:2] if r>0 else None

WALLS={'left':90.,'right':-90.,'back':0.,'front':180.}

def reliable(cv):
    c=cv.get('camera',{})
    return (cv.get('support',0)>=18 and min(cv.get('axis_support',[0]))>=5 and
            35<c.get('hfov',0)<123 and -83<c.get('yaw_deg',0)<-7)

def align(cam,cv,exif=None):
    # Near a single horizontal vanishing point, many focal lengths yield
    # indistinguishable residuals. Constrain it using the optical prior instead.
    c=dict(cam)
    if reliable(cv) and abs(c['yaw_deg']-cv['camera']['yaw_deg'])<24:
        c.update(cv['camera'])
    elif exif and 31<exif<126:
        c['hfov']=exif
    return c

def upright(cv, camera):
    """Vertical lines constrain roll even when only one wall is visible."""
    support=cv.get('axis_support', [])
    roll=cv.get('camera', {}).get('roll_deg')
    if len(support)==3 and support[2]>=10 and roll is not None:
        if abs(roll-camera['roll_deg'])<7 or reliable(cv):
            return float(roll), 1.25
    return float(camera['roll_deg']), 3.0


def surface(rec):
    """Reject clipped or inconsistent measurements of a horizontal upper face."""
    kind=rec.get('surface')
    if kind not in ('rectangle','circle') or not rec.get('ground'):
        return None
    top=rec.get('surface_box',[])
    if len(top)!=4:return None
    x,y,u,v=image_units(top)
    l,t,r,b=box_clip(rec['box'])
    if min(x,y,1000-u,1000-v)<5 or u-x<100 or v-y<12:return None
    if min(x-l,y-t,r-u,b-v)<-35 or abs(y-t)>65 or u-x<.58*(r-l):return None
    if kind=='circle' and not .79<rec['size'][0]/max(.01,rec['size'][1])<1.27:return None
    return dict(kind=kind,box=[x,y,u,v])


def footprint(m):
    """Sample the visible top, avoiding fictitious box corners on round furniture."""
    if m['surface']['kind']=='circle':
        theta=np.arange(36)*math.tau/36
        return np.column_stack([.5*np.cos(theta),.5*np.sin(theta),np.ones(len(theta))])
    return np.array([[x,y,1.] for x,y in product((-.5,.5),repeat=2)])


def separate_partitions(plan):
    """A near divider with furniture beyond it is not the outer room wall."""
    mods=plan['modules'][1:]
    for m in mods:
        if not m.get('ground') or m.get('binding') in ('mounted','opening'):continue
        wall=m.get('divider_side',m.get('wall'))
        if wall not in WALLS:continue
        axis=int(wall in ('front','back'))
        sign=1 if wall in ('right','back') else -1
        edge=m['origin'][axis]+sign*m['size'][1]/2
        outer=plan['room'][axis] if sign>0 else 0.
        depth=sign*(outer-edge)
        beyond=any(o is not m and sign*(o['origin'][axis]-edge)>.60 for o in mods)
        if 'divider_side' in m or (depth>max(.85,plan['room'][axis]*.18) and beyond):
            m.update(wall='free',divider_side=wall)
            m.pop('binding',None)


def layout(plan,cv,aspect,final=False):
    """Joint reprojection fit. An anchor names a point in an object's
    local unit box. Each prior is measured anew by the two photo readers."""
    mods=plan['modules'][1:]
    require(0<len(mods)<=30,'invalid number of assemblies')
    separate_partitions(plan)
    cam=plan['camera']
    optical=reliable(cv) and abs(cam['yaw_deg']-cv['camera']['yaw_deg'])<24
    initial_cam=cv['camera'] if optical else plan.get('lens_prior',cam)
    r0=np.array([*plan['room'],*cam['p'],*[initial_cam[k] for k in ANGLES]],float)
    roll,slack=upright(cv,initial_cam)
    r0[8]=np.clip(roll,-12.9,12.9)
    surfaces=[(i,footprint(m),np.asarray(m['surface']['box'])) for i,m in enumerate(mods) if m.get('surface')]
    round_ids=[i for i,_,_ in surfaces if mods[i]['surface']['kind']=='circle']
    R=np.array([turn(m['yaw_deg']) for m in mods])
    sizes=np.array([m['size'] for m in mods],float)
    observed=np.array([m['box'] for m in mods],float)
    centers=np.array([m['origin'] for m in mods],float)
    priors=np.asarray([m.get('nominal',m['size']) for m in mods])
    bounds0=np.column_stack([centers,sizes])
    span=np.clip(priors,.03,17)
    lo=np.column_stack((np.tile([.003,.003,0.],(len(mods),1)),np.maximum(.021,span*[.65,.64,.72])))
    hi=np.column_stack((np.tile([18.,18.,7.5],(len(mods),1)),np.minimum(22,span*[1.44,1.43,1.34])))
    fl=np.r_[[1.8,1.8,2.08,.07,.05,.45,-91,-19,-13,31],lo.ravel()]
    fh=np.r_[[18.,18.,7.6,17.97,9.,2.95,32,46,13,126],hi.ravel()]
    fl[8]=max(fl[8],r0[8]-slack)
    fh[8]=min(fh[8],r0[8]+slack)
    floor=np.array([m.get('ground',True) for m in mods])
    # A wall-hung panel that almost reaches the floor should keep its small gap.
    for i,m in enumerate(mods):
        if not floor[i] and m.get('wall') in WALLS and 0<=centers[i,2]<.12 and sizes[i,2]>1.2:
            fh[12+6*i]=centers[i,2]+.035
    f0=np.clip(np.r_[r0,bounds0.ravel()],fl+.00001,fh-.00001)
    base=corners([-.5,-.5,0],[.5,.5,1])
    sample=np.tile(np.pad(base,((0,5),(0,0))),(len(mods),1,1))
    extra=[];pixels=[]
    for i,m in enumerate(mods):
        for j,e in enumerate(m.get('anchors',[])[:5]):
            q=np.asarray(e['at'])
            if max(abs(q[:2]))>.55 or not -.03<=q[2]<=1.05:continue
            sample[i,8+j]=q
            extra.append((i,8+j));pixels.append(e['pixel'])
    if extra:ix,jx=np.array(extra).T
    masks=np.array([m.get('profile','solid')!='solid' for m in mods])
    sigma=np.where(masks[:,None],[27.,20.,27.,17.],[15.,10.,15.,11.])
    sparse=np.array([i for i,m in enumerate(mods) if m.get('size_prior') and
                     m.get('profile')=='irregular' and min(m['size_prior'])>0],dtype=int)
    shape_prior=np.array([mods[i]['size_prior'] for i in sparse])
    edges=np.array([m['wall'] for m in mods])
    pads=np.array([m.get('wall_gap',.035) for m in mods])
    pairs=np.array([(i,j) for i,j in combinations(range(len(mods)),2)
                    if floor[i] and floor[j] and min(sizes[i,2],sizes[j,2])>.035],dtype=int).reshape(-1,2)
    a,b=pairs.T
    axes=np.concatenate((R[a,:2,:2],R[b,:2,:2]),axis=2)
    A=abs(np.einsum('nij,nik->njk',axes,R[a,:2,:2]))
    B=abs(np.einsum('nij,nik->njk',axes,R[b,:2,:2]))
    marks=plan.get('boundary',[])
    # Loose chairs can slide under an open frame. Exact packing follows mesh generation.
    pad=np.zeros(len(pairs))
    for j,(ia,ib) in enumerate(pairs):
        if ia in round_ids or ib in round_ids:
            pad[j]=min(.22,.28*min(*sizes[ia,:2],*sizes[ib,:2]))
    equal=[(i,j) for i,j in pairs if np.all(np.abs(np.log(span[i]/span[j]))<.04)]
    focus=np.sqrt(np.maximum(0,observed[:,2]-observed[:,0])*np.maximum(0,observed[:,3]-observed[:,1]))/1000
    confidence=np.clip(.50+focus*1.8,.55,1.4)
    # A consistently distant background must stay behind the main foreground.
    depths=(centers-r0[3:6])@(-basis(initial_cam)[:,2])
    layers=[(i,j) for i in range(len(mods)) for j in range(len(mods))
            if floor[i] and floor[j] and depths[i]>.2 and depths[j]>depths[i]*1.6
            and observed[i,3]>observed[j,3]+110 and observed[i,3]<995]

    def loss(f,weight,record=False):
        room=f[:3];eye=f[3:6]
        q=f[10:].reshape(-1,6)
        pos=q[:,:3].copy();pos[floor,2]=0
        xy=pos[:,:2];size=q[:,3:]
        cloud=np.einsum('nkj,nij->nki',sample*size[:,None,:],R)+pos[:,None,:]-eye
        lens=basis(dict(zip(ANGLES,f[6:10])))
        foc=500/np.tan(np.radians(f[9])*.5)
        def project3(cam):
            return cam[...,:2]*[foc,-foc*aspect]/np.maximum(-cam[...,2:],.07)+500
        uv=project3(cloud@lens)
        rect=np.concatenate((uv[:,:8].min(1),uv[:,:8].max(1)),axis=1)
        top_errors=[]
        for i,outline,goal in surfaces:
            rim=project3(((outline*size[i])@R[i].T+pos[i]-eye)@lens)
            box=np.r_[rim.min(0),rim.max(0)]
            top_errors.extend((box-goal)/[11.,9.,11.,9.])
            if i in round_ids:
                rect[i,:3]=box[:3]
                # A circular pedestal does not touch all four corners of its floor box.
                foot=outline*[.78,.78,0.]
                rect[i,3]=project3(((foot*size[i])@R[i].T+pos[i]-eye)@lens)[:,1].max()
                # The projected diameter and the ellipse height constrain elevation together.
                top_errors.append(((box[3]-box[1])-(goal[3]-goal[1]))/6.)
                top_errors.append(np.log(size[i,0]/size[i,1])/.035)
        # Touching a crop edge constrains only one side of the projection.
        rect=np.where((observed<6)&(rect<0),0,rect)
        rect=np.where((observed>994)&(rect>1000),1000,rect)
        if record:return rect
        optics=[.70,.49,.42,1.85] if optical else [2.4,2.65,.62,6.4]
        if surfaces:optics[1]=max(optics[1],3.)
        costs=[(f[:10]-r0)/[.68,.88,.29,.64,.035,.14,*optics],
               (rect-observed)/sigma, (q[:,2]-centers[:,2])/.103,
               (xy-centers[:,:2])/(.43 if not final else .20),
               (size-sizes)/(np.maximum(.074,sizes)*[.165,.139,.117]),
               (size-priors)/(np.maximum(.07,span)*[.237,.188,.158])]
        if len(sparse):
            # Corners of air can project beyond the measured outline. Discount
            # excess width symmetrically, preserving the image-center residual.
            residual=rect[sparse]-observed[sparse]
            excess=np.maximum(0.,residual[:,2]-residual[:,0])
            costs[1][sparse,0]+=.30*excess/sigma[sparse,0]
            costs[1][sparse,2]-=.30*excess/sigma[sparse,2]
            scale=np.log(size[sparse]/shape_prior)
            costs.append((scale[:,:2]-scale[:,2:])/.185)
        costs[1]*=confidence[:,None]
        if top_errors:costs.append(np.asarray(top_errors))
        if equal:
            costs.append(np.array([np.log(size[i]/size[j])/.055 for i,j in equal]))
        if layers:
            distance=(pos-eye)@(-lens[:,2])
            costs.append(np.array([min(0.,distance[j]-1.32*distance[i])/.045 for i,j in layers]))
        if extra:
            delta=(uv[ix,jx]-pixels)/13.
            costs.append(9*np.tanh(delta/9)*confidence[ix,None])

        for k in marks:
            corner=(np.array(k['xyz'])*room)-eye
            if k['xyz'][2]:corner[2]-=plan.get('recess',0.)
            costs.append((project3(corner@lens)-k['pixel'])/14.)
        r=size[:,:2]*.5
        reach=np.einsum('nij,nj->ni',abs(R[:,:2,:2]),r)
        margins=np.column_stack((xy-reach,room[:2]-xy-reach))
        for j,wall in enumerate(('left','front','right','back')):
            sel=edges==wall
            costs.append((margins[sel,j]-pads[sel])/np.where(floor[sel],.032,.006))
        costs.extend([np.minimum(0,margins-.003)*weight,
            np.maximum(0,pos[:,2]+size[:,2]-room[2]+.018)*weight,
            np.maximum(0,eye-room+.11)*weight])
        if len(pairs):
            delta=np.abs(np.einsum('nij,ni->nj',axes,xy[a]-xy[b]))
            separated=delta-np.einsum('nij,nj->ni',A,r[a])-np.einsum('nij,nj->ni',B,r[b])
            costs.append(np.minimum(0,separated.max(1)+pad-.025)*weight)
        return np.concatenate([c.ravel() for c in costs])
    x=f0
    for w,n in ((28.,21),(180.,24)):
        x=least_squares(lambda z:loss(z,w),x,bounds=(fl,fh),loss='soft_l1',f_scale=2.4,max_nfev=n,
                        ftol=1e-5,xtol=2e-5).x
    result=dict(camera_before=cam,calibrated=optical,roll_prior=roll,surfaces=len(surfaces),initial=loss(f0,1,True).round(2).tolist(),
                predicted=loss(x,1,True).round(2).tolist(),measured=observed.tolist(),anchors=len(extra))
    plan['room']=x[:3].round(5).tolist()
    plan['camera']=dict(p=x[3:6].round(5).tolist(),**dict(zip(ANGLES,x[6:10].round(5).tolist())))
    plan['modules'][0]['size']=plan['room']
    for i,(row,m) in enumerate(zip(x[10:].reshape(-1,6),mods)):
        m['origin']=row[:3].round(5).tolist()
        if floor[i]:m['origin'][2]=0.
        m['size']=row[3:].round(4).tolist()
        if m['wall'] in WALLS and not floor[i]:
            center=m['origin'];k=int(m['wall'] in ('front','back'))
            coord=m['size'][1]/2+max(.001,pads[i])
            center[k]=round(plan['room'][k]-coord if m['wall'] in ('back','right') else coord,5)
    return result

def rig(plan):
    """Choose distinct supplementary views from the fitted geometry."""
    cam=plan['camera'];w,d,h=plan['room']
    z=h-plan.get('recess',0.)
    def importance(m):
        a,b,c,e=m['box']
        return (c-a)*(e-b)*(1+math.sqrt(m['min_hinges']+m['min_slides']+.5*m['min_free']))
    views=[];seen=[]
    for m in sorted(plan['modules'][1:],key=importance,reverse=True):
        size=m['size']
        target=np.array(m['origin'])+[0,0,size[2]*.59]
        if any(np.linalg.norm(target-v)<.8 for v in seen):continue
        direct=np.asarray(cam['p'])-target
        direct/=max(np.linalg.norm(direct),.1)
        front=turn(m['yaw_deg'])@np.array([.23,-1,.33])
        ray=direct*.71+front*.29
        ray[2]=max(.21,ray[2])
        distance=max(1.,max(size)*1.16)
        point=np.clip(target+ray*distance,[.14,.14,1.06],[w-.15,d-.15,z-.14])
        for other in plan['modules'][1:]:
            pt=turn(other['yaw_deg']).T@(point-other['origin'])
            sz=np.array(other['size'])
            if np.all(abs(pt[:2])<=sz[:2]/2+.14) and pt[2]<sz[2]+.11:
                point[2]=min(z-.11,sz[2]+other['origin'][2]+.24)
        if np.linalg.norm(point-target)<.66:continue
        view=orbit(target,point-target,69)
        if abs(view['down_deg'])>78:continue
        views.append(view);seen.append(target)
        if len(views)==3:break
    plan['views']=views+[dict(cam)]*(3-len(views))
