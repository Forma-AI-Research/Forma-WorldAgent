"""Renderer transfer from real RTX exposure brackets, never a pixel correction.

Probe only the reference camera and use a temporary stage. The measured transfer
belongs to USD export, leaving the reviewed Cycles appearance lock untouched.
"""
from pathlib import Path
import math,os,sys,shutil,tempfile,zipfile
import numpy as np
from PIL import Image
from .common import read,dump,sha,require,clean
from . import remote

def rgb(p,shape=None):
    with Image.open(p) as im:
        w,h=shape or (224,max(32,round(224*im.height/im.width)))
        return np.asarray(im.convert('RGB').resize((w,h),Image.Resampling.BOX),np.float64)

def estimate(ref,views):
    """Find one energy scale, suppressing outliers and protecting highlights."""
    ordered=sorted(views)
    require(ordered==[.5,1.,2.,4.,8.],'missing exposure bracket')
    coeff=np.array([.2126,.7152,.0722])
    source=ref@coeff
    require(ref.ndim==3 and ref.shape[-1]==3 and np.isfinite(ref).all(),'invalid target')
    def stats(x):
        return dict(luma_percentiles=np.percentile(x,[10,30,50,70,90]).round(3).tolist(),
                    white=float(np.mean(x>248)),black=float(np.mean(x<7)))
    desired=stats(source)
    target_white=desired['white'];target_black=desired['black']
    def score(x):
        # An energy change must explain broad deviations in the same view.
        d=np.abs(x-source)
        levels=np.percentile(x,[20,50,80])
        rank=np.mean(abs(levels-target_levels))
        return float(.65*np.minimum(d,85.).mean()+.35*rank+
                     160*max(0.,np.mean(x>248)-target_white-.008)+
                     85*max(0.,np.mean(x<7)-target_black-.015))
    target_levels=np.percentile(source,[20,50,80])
    observed=[]
    for gain in ordered:
        image=views[gain]
        require(image.shape==ref.shape and np.isfinite(image).all(),'invalid exposure frame')
        x=image@coeff
        observed.append(dict(scale=gain,score=round(score(x),4),**stats(x)))
    original=observed[ordered.index(1.)]
    baseline=original['score']
    data=dict(scale=1.,baseline=baseline,expected=baseline,source=desired,observations=observed)
    medians=np.array([s['luma_percentiles'][2] for s in observed])
    if (np.any(np.diff(medians)<-2.) or np.ptp(medians)<14 or source.std()<4 or
        max(views[1.].std(),views[2.].std())<4):
        return dict(data,reason='unreliable exposure response')
    # Interpolate between adjacent measured responses in log exposure space.
    # Reject solutions which do not improve an actual sampled image.
    if min(v['score'] for v in observed)>baseline-1.5:
        return dict(data,reason='no material sampled improvement')
    best=(baseline,0.)
    for a,b in zip(ordered,ordered[1:]):
        x,y=views[a]@coeff,views[b]@coeff
        for t in np.linspace(0.,1.,17):
            ev=math.log2(a)+t
            cost=score((1-t)*x+t*y)+.55*abs(ev)
            if cost<best[0]:best=(float(cost),float(ev))
    if best[0]>=baseline-1.5:return dict(data,reason='small improvement')
    return dict(data,scale=round(2.**best[1],7),reason='measured response',expected=round(best[0],4))

def transfer(sc,root):
    path=root/'rtx_transfer.json'
    if not path.is_file():return sc
    record=read(path)
    require(record['scene']==sha(root/'scene.json') and record['mesh_index']==sha(root/'meshes.json'),
            'stale RTX transfer')
    gain=float(record['scale'])
    require(.5<=gain<=8 and math.isfinite(gain),'invalid RTX transfer')
    return dict(sc,rtx_factor=float(sc.get('rtx_factor',108.))*gain)

def measure(job,root):
    report=root/'rtx_transfer.json'
    if report.exists() or (root/'rtx_meter').exists() or not remote.available():return
    if not (root/'reference.png').exists():return
    if not read(root/'scene.json').get('actions_frozen'):return
    try:
        # Use the exact materials, transforms and light powers of this candidate.
        with tempfile.TemporaryDirectory(prefix='meter_',dir=root) as temp:
            stage=Path(temp)
            for key in ('scene.json','meshes.json','meshes.npz','textures.json'):
                os.link(root/key,stage/key)
            shutil.copytree(root/'textures',stage/'textures',copy_function=os.link)
            job.process('meter_usd',[sys.executable,'-B','-m','forma.usd',stage],timeout=900)
            folder=root/'rtx_meter'
            result=remote.request(stage,folder,'meter',job,timeout=420)
            ref=rgb(root/'reference.png')
            images={}
            for record in result['bracket']:
                k=int(record['index'])
                require(0<=k<5 and record['file']=='meter_%02d.png'%k,'exposure name')
                image=folder/record['file']
                require(sha(image)==record['sha256'],'exposure hash')
                images[float(record['scale'])]=rgb(image,ref.shape[1::-1])
            require(len(images)==len(result['bracket'])==5,'bracket count')
            fit=estimate(ref,images)
            fit.update(scene=sha(root/'scene.json'),mesh_index=sha(root/'meshes.json'),preview=sha(stage/'scene.usd'),
                target=sha(root/'reference.png'),worker=result['worker_sha256'],bracket=result['bracket'])
        dump(report,fit)
        job.event('rtx.meter',revision=root.name,sha256=sha(report),scale=fit['scale'],
                  before=fit['baseline'],expected=fit['expected'],reason=fit['reason'])
    except (OSError,RuntimeError,TypeError,KeyError,IndexError,ValueError,zipfile.BadZipFile) as exc:
        # This probe is advisory. Never replace a failed full RTX review.
        job.event('rtx.meter_unavailable',revision=root.name,reason=clean(str(exc))[:320])
