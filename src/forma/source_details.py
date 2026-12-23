"""Evidence for small, individually authored parts.

Attach source pixels only to existing model requests. Selection affects the
choice of inspection views, never the inventory, geometry or verdict.
"""
from PIL import Image,ImageDraw
import numpy as np
import cv2
from .common import dump,read,sha,stem

GUIDE=('Original crops with context. Names are provisional location IDs. '
       'Read silhouette, thickness, cutouts, surface layout, color and contact first. '
       'Use visible evidence over the initial guess. Keep the same ID if corrected. '
       'Preserve diagnostic details, mark ambiguity and avoid inventing hidden features.')

def bounds(rect,wh,pad=0.):
    x,y,u,v=np.asarray(rect,dtype=float)*np.array(wh*2)/1000.
    dx=(u-x)*pad;dy=(v-y)*pad
    return (max(0,int(x-dx)),max(0,int(y-dy)),min(wh[0],round(u+dx)),min(wh[1],round(v+dy)))

def records(photo,modules):
    """Require real native detail. Ignore nearly flat or subpixel evidence."""
    for m in modules:
        if not m.get('details'):continue
        x,y,u,v=m['box']
        owner_area=(u-x)*(v-y)
        for name,rect in sorted(m['details'].items()):
            a,b,c,d=rect
            if max(c-a,d-b)>200 or (c-a)*(d-b)>.40*owner_area:continue
            tight=bounds(rect,photo.size)
            w,h=tight[2]-tight[0],tight[3]-tight[1]
            if min(w,h)<14 or max(w,h)<29:continue
            sample=photo.crop(tight).convert('L')
            sample.thumbnail((144,144))
            lum=np.asarray(sample,dtype=np.float32)
            span=float(np.ptp(np.percentile(lum,[4,96])))
            if span<13.:continue
            core=lum[2:-2,2:-2]
            texture=float(np.mean(np.abs(core-cv2.GaussianBlur(core,(5,5),1.)))) if core.size else 0.
            rank=round(float(np.log1p(min(w,h,130))*(1.+min(span,135.)/135.+min(10.,texture)/9.)),3)
            yield dict(owner=m['id'],part=name,target=rect,native=[w,h],rank=rank,
                       crop=list(bounds(rect,photo.size,.20)))

def card(photo,rows,path,columns,*,anonymous=False):
    w,h=288,172
    columns=min(columns,len(rows))
    page=Image.new('RGB',(w*columns,(h+24)*((len(rows)+columns-1)//columns)),'#eef2f4')
    draw=ImageDraw.Draw(page)
    for i,r in enumerate(rows):
        x=i%columns*w;y=i//columns*(h+24)
        patch=photo.crop(r['crop']).convert('RGB')
        factor=min((w-6)/patch.width,(h-4)/patch.height,3.)
        patch=patch.resize((max(1,round(factor*patch.width)),max(1,round(factor*patch.height))),Image.Resampling.LANCZOS)
        label=str(i+1) if anonymous else r['owner']+' / '+r['part']
        draw.text((x+6,y+2),label,font_size=14,fill='#142936')
        page.paste(patch,(x+(w-patch.width)//2,y+22+(h-patch.height)//2))
    path.parent.mkdir(parents=True,exist_ok=True)
    page.save(path)
    dump(path.with_suffix('.json'),dict(rows=rows,sha256=sha(path),source_size=photo.size))
    return (GUIDE,path,max(page.size))

def prepare(source,modules,folder,inventory=False):
    if not any(m.get('details') for m in modules):return []
    with Image.open(source) as photo:
        ranked=sorted(records(photo,modules),key=lambda r:(-r['rank'],r['owner'],r['part']))
        by_owner={}
        for row in ranked:by_owner.setdefault(row['owner'],[]).append(row)
        if inventory:
            # Discount a second crop of the same support, but keep a clear
            # observation ahead of a nearly blank crop from a different one.
            ranked=[(r['rank']/np.sqrt(i+1.),r) for g in by_owner.values() for i,r in enumerate(g[:2])]
            rows=[r for weight,r in sorted(ranked,key=lambda pair:-pair[0])[:6]]
            return [card(photo,rows,folder/'overview.png',2)] if rows else []
        return [card(photo,group[:3],folder/'owners'/(stem(owner)+'.png'),1)
                for owner,group in by_owner.items()]

def owner_images(folder,owner):
    path=folder/'owners'/(stem(owner)+'.png')
    if not path.with_suffix('.json').is_file():return []
    record=read(path.with_suffix('.json'))
    if sha(path)!=record['sha256'] or any(r['owner']!=owner for r in record['rows']):
        raise ValueError('source detail evidence changed')
    return [(GUIDE,path,588)]

def pattern(patch,size):
    """Mean fine contrast, excluding the edge of an approximate extent."""
    a=np.asarray(patch.convert('L').resize(size,Image.Resampling.BOX),dtype=np.float32)
    e=cv2.GaussianBlur(a,(3,3),.55)-cv2.GaussianBlur(a,(7,7),1.5)
    return float(np.minimum(np.abs(e[2:-2,2:-2]),30.).mean())

def supplement(left,right,visibility,selected,limit=3):
    """Spend spare review slots on a loss of fine evidence at similar extent.

    Compare native image crops downsampled to a common resolution. Avoid
    counting enlarged source pixels or treating a bounding box as a mask.
    """
    skip={row['owner'] for row in selected}
    ranked=[]
    if len(selected)>=limit:return []
    for owner,group in visibility.items():
        if owner in skip:continue
        for part,obs in group.items():
            t=obs['target'];v=obs.get('visible')
            if part=='primary' or not v or not obs['pixels'] or max(t[2]-t[0],t[3]-t[1])>200:continue
            boxes=[bounds(r,im.size) for r,im in [(t,left),(v,right)]]
            sizes=np.array([[c-a,d-b] for a,b,c,d in boxes])
            if sizes.min()<10:continue
            size=sizes.min(0);size=tuple(np.maximum(10,np.rint(size*min(1.,105/max(size))).astype(int)))
            a,b=[pattern(im.crop(box),size) for im,box in zip((left,right),boxes)]
            if a<1.4 or b>.82*a:continue
            # Favor crisp, well resolved source cues. A large fractional
            # difference in a nearly blank patch carries little information.
            priority=(a-b)*float(np.sqrt(a)*np.log1p(min(size)))
            ranked.append((priority,dict(owner=owner,part=part,target=t,seen=v,pixels=obs['pixels'],
                reason='inspect_surface_cues',fine_contrast=[round(a,3),round(b,3)])))
    result=[]
    for _,row in sorted(ranked,key=lambda x:(-x[0],x[1]['owner'],x[1]['part'])):
        if row['owner'] in skip:continue
        result.append(row);skip.add(row['owner'])
        if len(result)+len(selected)>=limit:break
    return result
