"""Feedback for broad finishes. Transfer statistics and line location, never image pixels."""
from collections import Counter,defaultdict
import cv2
import numpy as np
from PIL import ImageColor
from .enclosure import panels
from .fitting import unproject
from .common import read

SIDES=dict(floor=('floor',),walls=('left','right','front','back'),overhead=('ceiling',))

def principal(sc):
    """A well-supported, unique carrier of a finish on the actual boundary."""
    shell=[b for b in sc['bodies'] if b['module']=='shell']
    mats={m['name']:m for m in sc['palette'] if m['kind'] not in ('light','glass','mirror','screen','sheer')}
    primary={};used=defaultdict(set)
    for field,sides in SIDES.items():
        area=Counter()
        for side in sides:
            for (a,b,c,d),name in panels(shell,side,sc['room'],'vis'):
                if name in mats:
                    area[name]+=(c-a)*(d-b)
                    used[name].add(field)
        if not area:continue
        name,amount=area.most_common(1)[0]
        if amount>=.60*sum(area.values()):primary[field]=name
    return {k:mats[v] for k,v in primary.items() if len(used[v])==1}

def sheet_joint(source,mask,sc):
    """Estimate a sheet registration only from repeated line support inside
    a floor that the survey and material author already classified as seamed.
    Avoid silhouette boundaries and reject lines near physical wall edges.
    """
    h,w=mask.shape
    clear=cv2.erode(mask.astype('uint8'),np.ones((25,25),np.uint8))
    if not clear.any():return
    a=cv2.cvtColor(source,cv2.COLOR_RGB2GRAY).astype(np.float32)
    local=cv2.GaussianBlur(a,(0,0),.65)-cv2.GaussianBlur(a,(0,0),4.5)
    enhanced=np.clip(128+local*8,0,255).astype(np.uint8)
    found=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(enhanced)[0]
    if found is None:return
    hits=[]
    for x1,y1,x2,y2 in found.reshape(-1,4):
        length=float(np.hypot(x1-x2,y1-y2))
        if length<.042*w:continue
        pixel=np.clip(np.linspace([x1,y1],[x2,y2],35),0,[w-1,h-1])
        j,i=pixel.T.astype(int)
        if clear[i,j].mean()<.94:continue
        normal=np.array([y2-y1,x1-x2])/length
        # Similar surfaces on either side distinguish a joint from a tall edge.
        sample=[]
        for offset in (-5,5):
            u,v=np.clip(pixel+offset*normal,0,[w-1,h-1]).T.astype(int)
            sample.append(a[v,u])
        if np.median(np.abs(sample[1]-sample[0]))>10.:continue
        left,right=[unproject(sc['camera'],p*[1000/w,1000/h],sc['aspect'],0) for p in pixel[[0,-1]]]
        if left is None or right is None:continue
        diff=np.abs(right-left)
        if max(diff)<.1 or min(diff)>.065*max(diff):continue
        axis=int(np.argmin(diff))
        phase=float(.5*(left+right)[axis])
        if not .10<phase<sc['room'][axis]-.10:continue
        hits.append((axis,phase,length))
    choices=[]
    for axis,pos,_ in hits:
        agree=[(p,l) for ax,p,l in hits if ax==axis and abs(p-pos)<.036]
        if len(agree)<2:continue
        weight=sum(l for _,l in agree)
        if weight>=.16*w:choices.append((weight,axis,sum(p*l for p,l in agree)/weight))
    if choices:
        weight,axis,offset=max(choices)
        return dict(axis=axis,offset_m=round(offset,5),line_support_px=round(weight,2))

def settings(mat,field,row,edited=None):
    """One damped step. Preserve artistic roughness/metallic edits. Reject
    unreliable color feedback when large parts of the mask disagree.
    """
    src,out=row['source'],row['render']
    delta=np.subtract(src['median_rgb'],out['median_rgb'])
    tones=np.subtract(src['luma10_50_90'],out['luma10_50_90'])
    base=np.array(ImageColor.getrgb(mat['color']),float)
    change=dict(kind=mat['kind'])
    contrast=max(np.ptp(t['luma10_50_90']) for t in (src,out))
    good=contrast<105 and np.max(np.abs(delta))<45 and abs(tones[1])<42
    if good and np.max(np.abs(delta))>1.5 and row['frame_pct']>1.5:
        # Meter solves overall exposure. Adjust residual chroma more readily
        # than luminance, especially for intrinsically bright surfaces.
        aim=base+np.clip(.56*delta.mean()+1.16*(delta-delta.mean()),-10,10)
        if edited:
            suggested=np.array(ImageColor.getrgb(edited['color']))
            aim=.72*aim+.28*np.clip(suggested,base-16,base+16)
        change['color']='#%02X%02X%02X'%tuple(np.rint(aim).clip(2,254).astype(int))
    if field=='floor' and row['frame_pct']>2. and contrast<130:
        grain=mat.get('detail_gain',1.)
        if mat['kind'] in ('seamed','resilient','tile','carpet','stone','marble','wood','planks','concrete'):
            a,b=src['fine50_95'],out['fine50_95']
            # The upper percentile also responds to registration edges. A
            # flat source and a busy rendering should decrease contrast too.
            ratio=((a[0]+.22)/(b[0]+.22))**.67*((a[1]+1.1)/(b[1]+1.1))**.33
            if not .86<ratio<1.15:
                change['detail_gain']=round(float(np.clip(grain*np.clip(ratio**.52,.80,1.29),.48,2.20)),3)
        if mat['kind']=='seamed' and row.get('joint'):
            change['registered_seam']=row['joint']
            scale=(src['edge_pct']+.76)/(out['edge_pct']+.76)
            change['seam_gain']=round(float(np.clip(mat.get('seam_gain',1.)*np.clip(scale**.20,.87,1.18),.6,1.67)),3)
    return change

def refine(plan,sc,root,review):
    data=read(root/'surface_check.json')['fields']
    actions={}
    if ('illumination' in review.get('below_target',[]) or 'overhead' in review.get('below_target',[])):
        from .light_observation import halo_gain,dispersed_after_resize
        from .emitter_registration import propose
        spans=data.get('overhead',{}).get('highlight_strokes')
        if spans and not sc.get('emitter_registration') and sc.get('camera')==plan.get('camera'):
            registration=propose(sc,spans)
            if registration:
                plan['emitter_fit']=registration
                actions['registered_light']=registration
        old=plan.get('lens_scatter',0.)
        strength=dispersed_after_resize(halo_gain(data,old),actions.get('registered_light'))
        emitters={m['name'] for m in sc['palette'] if m['kind']=='light'}
        if not any(v.get('mat') in emitters for b in sc['bodies'] if b['module']=='shell' for v in b['vis']):
            strength=0.
        if strength!=old:
            plan['lens_scatter']=strength
            actions['lens_scatter']=strength
    edits={p['material'] for p in review['palette_edits']}
    controls=plan.setdefault('surface_controls',{})
    for field,mat in principal(sc).items():
        if field not in data or field not in review.get('below_target',[]):continue
        name=mat['name']
        proposed=plan['finishes'].get(name) if name in edits else None
        new=settings(mat,field,data[field],proposed)
        if len(new)==1:continue
        actions[name]=dict(new,field=field)
        prev=controls.get(name,{})
        if prev.get('kind')!=mat['kind']:prev={}
        # Persist the base color as a finish edit. A later author can
        # change the family without inheriting incompatible texture controls.
        if 'color' in new:
            plan['finishes'].setdefault(name,{})['color']=new.pop('color')
        if len(new)>1:controls[name]=dict(prev,**new)
    return actions
