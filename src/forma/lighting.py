"""Fit physically rendered illumination without projecting or copying photo detail.
The Cycles worker has no input photo. The CPU optimizer adjusts one power per
source group, a bounded common white balance and a single camera exposure.
"""
import sys
from pathlib import Path
import numpy as np
from .common import read,dump,sha,sha_bytes,encode,require

def read_pixels(a):
    h,w=a.shape[:2]
    return a.reshape(h//4,4,w//4,4,*a.shape[2:]).mean(axis=(1,3))

def response_curve(measured):
    """Measure the active Blender view transform with neutral luminances."""
    x,y=measured.T
    q=np.rint(x*20).astype(int)
    order=np.argsort(q)
    levels,idx,cnt=np.unique(q[order],return_index=True,return_counts=True)
    means=np.add.reduceat(y[order].astype(float),idx)/cnt
    good=(cnt>=6)&(levels>=-340)&(levels<=240)
    xs,ys=levels[good]/20,means[good]
    require(len(xs)>1 and np.ptp(ys)>.035,'invalid display response measurement')
    return np.stack((np.r_[-38.,xs,23.],np.r_[0.,np.maximum.accumulate(ys),1.]))

def area_groups(lamps,room,limit=7):
    """Cluster similar emitters before metering. Distance includes the aim
    of a source so wall washes are not tied to nearby downlights or fills."""
    if len(lamps)<=limit:return [[l['name']] for l in lamps]
    size=max(float(max(room)),.1)
    def point(l):
        p=np.asarray(l['p'])
        direction=np.asarray(l['target'])-p
        beam=direction/max(.001,np.linalg.norm(direction))
        shape=np.sort(np.broadcast_to(l['size'],(2,)))
        return np.r_[p/size,beam*.74,.24*np.log(shape+.04),
                     .10*np.log(l['power']+.05),np.asarray(l['color'])*.72]
    centers=np.asarray([point(l) for l in lamps])
    # Deterministic Ward linkage; keep input order within each group.
    from scipy.cluster.hierarchy import linkage,cut_tree
    labels=cut_tree(linkage(centers,method='ward'),n_clusters=limit).ravel()
    return [[l['name'] for i,l in enumerate(lamps) if labels[i]==n] for n in dict.fromkeys(labels)]

def partition(sc):
    groups=[dict(type='ambient',names=[])]
    lamps=sorted(sc['lights'],key=lambda l:-l['power'])
    require(len({l['name'] for l in lamps})==len(lamps),'duplicate light name')
    for names in area_groups(lamps,sc.get('room',(1.,))):
        groups.append(dict(type='area',names=names))
    for kind in ('light','sheer','screen'):
        names=[m['name'] for m in sc['palette'] if m['kind']==kind]
        # Different emitting surfaces need not have a common luminance.
        # Bound the number of passes independently of scene complexity.
        for i,name in enumerate(names):
            if i<7:groups.append(dict(type='emission',kind=kind,names=[name]))
            else:groups[-1]['names'].append(name)
    return groups

def signature(sc):
    # Opaque occluders and reflectances affect the probes as well.
    key=dict(camera=sc['camera'],lamps=sc['lights'],materials=sc['palette'],
             geometry=[[b['p'],b['R'],b['vis']] for b in sc['bodies']])
    return sha_bytes(encode(key).encode())

def surface_exposure(source,render,propose):
    """One global EV trim from mutually smooth, registered regions.

    The high-contrast edges that dominate the whole-frame error should not
    force large flat surfaces off tone. Refuse trades with obvious clipping
    or significant global regression. Nothing is composited into a view.
    """
    from scipy.ndimage import gaussian_filter
    def spread(a):
        return np.sqrt(np.maximum(0.,gaussian_filter(a**2,1.)-gaussian_filter(a,1.)**2))
    target=gaussian_filter(source,.64)
    reliable=(spread(source)<.042)&(spread(render)<.05)&(abs(render-target)<.165)&(target>.12)&(target<.945)
    coverage=float(reliable.mean())
    def diagnostics(a):
        err=abs(a-target)
        return float(err[reliable].mean()),float(err.mean()),float((a>.97).mean())
    shift=0.
    evidence=dict(coverage=round(coverage,4),ev=0.)
    if coverage<.16 or reliable.sum()<16:return evidence
    local,global_err,clip=diagnostics(render)
    loss=local+.27*global_err
    best=local
    for step in np.linspace(-.24,.24,41):
        if abs(step)<.001:continue
        loc,err,white=diagnostics(propose(step))
        if err>global_err+.0011 or white>max(clip,float((source>.97).mean()))+.0035:continue
        value=loc+.27*err+abs(step)*.005
        if value<loss and loc<local-.0007:
            loss=value;shift=step;best=loc
    return dict(evidence,ev=round(float(shift),4),mae_before=round(255*local,3),mae_after=round(255*best,3))

def solve(groups,basis,joint,display,curve,photo,local_peak=None):
    from scipy.optimize import least_squares,lsq_linear
    from scipy.ndimage import gaussian_filter
    require(basis.ndim==4 and len(basis)==len(groups) and basis.shape[1:]==joint.shape==photo.shape and
            display.shape==photo.shape[:2] and curve.shape[0]==2,'bad light measurements')
    require(all(np.isfinite(v).all() for v in (basis,joint,display,curve,photo)),'nonfinite radiometry')
    # Clamp the sampling discrepancy between independent estimates. Keep
    # each emitter's relative contribution at every measurement site.
    source=np.mean(photo,axis=-1)
    lin=joint.mean(-1)
    measured=basis.mean(-1).astype(float)
    total=np.sum(measured,axis=0)
    measured*=np.clip(lin/(total+1.e-7),.42,2.40)[None,:,:]
    y=gaussian_filter(source,.64).ravel()
    basis=gaussian_filter(measured,(0,.64,.64)).reshape(len(groups),-1)
    x0=np.sum(basis,axis=0)
    cx,cy=curve
    def tone(linear):return np.interp(np.log2(np.maximum(linear,1.e-10)),cx,cy)
    levels=np.array([.055,.13,.23,.34,.45,.50,.60,.73,.84,.90,.945,.978])
    ref=np.quantile(y,levels)
    steps=np.arange(-3.2,2.41,.10)
    base_level=float(min(steps,key=lambda e:np.mean(np.abs(tone(x0*2**e)-y))+
                         .86*np.mean(abs(np.quantile(tone(x0*2**e),levels)-ref))))
    def predict(scales):
        return tone(np.einsum('i,ij->j',np.exp2(scales),basis))
    low=[];high=[]
    for g in groups:
        limits=(-3.,3.2)
        if g['type']=='emission':limits=(-2.6,5.45) if g['kind']!='screen' else (-1.,1.)
        if g['type']=='ambient':limits=(-3.9,2.2)
        low.append(max(-6.2,base_level+limits[0]));high.append(min(5.8,base_level+limits[1]))
    # Robust spatial residuals constrain the broad gradients. Sorted values
    # also anchor overall contrast despite occlusion and registration error.
    bright=y>max(.72,ref[9])
    # Match the gradients of large regions independently of small object
    # contrast and shadow misregistration. Weight well-populated tone bands
    # only, using local averages to avoid fitting individual light pixels.
    yy,xx=np.indices(source.shape)
    block=(np.floor(yy*5/source.shape[0])*7+np.floor(xx*7/source.shape[1])).astype(int).ravel()
    counts=np.maximum(1,np.bincount(block))
    bands=np.sqrt(np.array([1.15,1.1,1.,1.,1.,1.,1.,2.4,2.65,2.1,1.72,1.]))
    # A broad, bright opening can otherwise be a local minimum when most
    # of the room is dark. Match its mean as well as overall spatial detail.
    # A small misregistration of a narrow emitter against a dark field
    # can otherwise turn the light almost off. Use the measured highlights
    # in its immediate vicinity, and downweight large registration edges.
    std=np.sqrt(np.maximum(0.,gaussian_filter(source**2,1.)-gaussian_filter(source,1.)**2))
    weight=1.14/(1.+(std.ravel()/.09)**2)**.42
    spots=[]
    if local_peak is not None:
        for i,g in enumerate(groups):
            if g.get('kind')!='light':continue
            region=measured[i]>.35*measured[i].max()
            if region.sum()<2 or measured[i].max()<.12 or region.mean()>.09:continue
            goal=float(np.median(local_peak[region]))
            if goal>.83:
                spots.append((i,float(np.median(measured[i][region])),goal))
    def cost(scales):
        pred=predict(scales)
        d=pred-y
        spatial=weight*d/(1.+(d/.184)**2)**.25
        patch=d[bright].mean()*.15*np.sqrt(len(y)) if bright.sum()>.014*len(y) else 0.
        field=np.bincount(block,weights=np.clip(d,-.19,.19))/np.sqrt(counts)*.61
        quantile=(np.quantile(pred,levels)-ref)*np.sqrt(len(y)/len(levels))*1.08*bands
        reg=(scales-base_level)*np.sqrt(len(y))*.0043
        highlight=[(tone(energy*2**scales[i])-goal)*np.sqrt(len(y))*.19
                   for i,energy,goal in spots]
        return np.r_[spatial,quantile,field,reg,patch,highlight]
    # Differences of ~1e-8 can disappear in a float32 tone map.
    start=np.ones(len(groups))*base_level
    # Independently invert the measured display curve for an alternate
    # initialization. This is bounded radiometry, no image projected onto assets.
    linear_goal=np.exp2(np.interp(np.clip(y,.055,.952),cy,cx))
    weights=1./(.18+linear_goal)
    seed=lsq_linear(basis.T*weights[:,None],linear_goal*weights,
                    bounds=(np.exp2(low),np.exp2(high)),max_iter=64)
    candidates=[start]
    for init in (start,np.clip(np.log2(seed.x),low,high)):
        solved=least_squares(cost,init,bounds=(low,high),max_nfev=46,diff_step=3.e-4,
                             ftol=1.e-6,xtol=1.e-5)
        candidates.append(solved.x)
    scales=min(candidates,key=lambda z:np.linalg.norm(cost(z)))
    exposure=float(np.clip(np.median(scales),base_level-.65,base_level+.65))
    gains=np.exp2(scales-exposure)
    def exposed(ev):return predict(scales+ev).reshape(source.shape)
    field_fit=surface_exposure(source,exposed(0.),exposed)
    scales=scales+field_fit['ev']
    exposure+=field_fit['ev']
    # Estimate a common, modest white-point correction from muted midtones
    # where input and simulation agree on the broad luminance range.
    window=(source>.19)&(source<.84)&(np.ptp(photo,axis=-1)<.215)&(np.abs(source-display)<.45)&(lin>.014)
    balance=np.ones(3)
    if window.sum()>.06*window.size:
        goal=np.median(np.log((photo[window]+.04)/(source[window,None]+.04)),axis=0)
        prior=np.median(np.log((joint[window]+.005)/(lin[window,None]+.005)),axis=0)
        correction=2.18*goal-prior
        balance=np.exp(np.clip((correction-correction.mean())*.8,-.24,.24))
    def stats(a):return (np.percentile(a,[5,25,50,75,95])*255).round(1).tolist()
    def err(a):return round(float(abs(a.ravel()-y).mean()*255),3)
    return dict(groups=groups,surface_exposure=field_fit,exposure=round(exposure,6),gain=gains.round(7).tolist(),balance=balance.round(6).tolist(),
                reference=stats(source),initial=stats(display),estimated=stats(predict(scales)),
                initial_error=err(display),estimated_error=err(predict(scales)),exposure_only_error=err(predict(start)))

def apply(sc,fit):
    if not fit:return
    require(fit['signature']==signature(sc) and fit['groups']==partition(sc),'stale light calibration')
    lamps={l['name']:i for i,l in enumerate(sc['lights'])}
    mats={m['name']:i for i,m in enumerate(sc['palette'])}
    sc['exposure']=fit['exposure']
    require(-5<=sc['exposure']<=5,'unreasonable exposure')
    correction=np.array(fit['balance'])
    require(correction.shape==(3,) and min(correction)>.70 and max(correction)<1.40,'invalid white point')
    def white(rgb):
        val=np.asarray(rgb)*correction
        scale=max(1.,float(val.max()))
        return (val/scale).round(7).tolist(),scale
    for group,power in zip(fit['groups'],fit['gain'],strict=True):
        require(.001<=power<=90,'invalid lamp power')
        if group['type']=='ambient':
            color,k=white([.83,.89,1.])
            sc.update(sky_gain=k*power,sky_color=color)
        for n in group['names']:
            if group['type']=='area':
                i=lamps[n];l=sc['lights'][i]
                color,k=white(l['color'])
                sc['lights'][i]=dict(l,color=color,power=round(min(10000,l['power']*k*power),7))
            if group['type']=='emission':
                i=mats[n]
                sc['palette'][i]=dict(sc['palette'][i],emission_gain=power)
    sc['photometry_sha256']=sha_bytes(encode(fit).encode())

def measure(job,root,sc,photo):
    from .surfaces import bake
    from PIL import Image
    stage=root/'meter';stage.mkdir(parents=True)
    dump(stage/'scene.json',sc)
    w=320;h=max(64,min(536,int(round(w/sc['aspect']/4))*4))
    groups=partition(sc)
    dump(stage/'lighting_input.json',dict(size=[w,h],groups=groups))
    bake(sc,stage,job.root/'texture_cache')
    job.process('blender_balance',[sys.executable,'-m','forma.compute',stage,'balance'],timeout=410)
    with Image.open(photo) as original:
        from scipy.ndimage import maximum_filter
        rgb=original.convert('RGB')
        reference=np.asarray(rgb.resize((w//4,h//4),Image.Resampling.BOX),float)/255.
        meter=np.asarray(rgb.resize((w*2,h*2),Image.Resampling.BOX),float).mean(-1)/255.
        peak=maximum_filter(np.percentile(meter.reshape(h//4,8,w//4,8),95,axis=(1,3)),3)
    with np.load(stage/'radiance.npz',allow_pickle=False) as probes:
        fit=solve(groups,**dict(probes),photo=reference,local_peak=peak)
    fit.update(signature=signature(sc),measurement=sha(stage/'radiance.npz'))
    dump(root/'lighting.json',fit)
    job.event('light.measured',revision=root.name,count=len(groups),source=fit['reference'],
              before=fit['initial'],estimated=fit['estimated'],error=fit['estimated_error'],
              exposure=fit['exposure'],sha256=sha(root/'lighting.json'))
    return fit
