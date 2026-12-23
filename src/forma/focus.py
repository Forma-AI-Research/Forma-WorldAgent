"""Matched image regions, visibility and quantitative feedback for persistent discrepancies."""
from pathlib import Path
from collections import Counter
import numpy as np
import math,ctypes,json,sys
from PIL import Image
from .common import BASE,HERE,read,dump,sha,require,encode
from .brain import obj,array,TEXT,vec,NUM
from .assembly import by_id
from .optics import basis,focal

def body_buffer(root,scene,size):
    w,h=size;bodies=by_id(scene);idx={k:i+1 for i,k in enumerate(bodies)}
    fn=ctypes.CDLL(str(BASE/'.runtime/project.so')).project
    def nd(t):return np.ctypeslib.ndpointer(dtype=t,flags=('C_CONTIGUOUS','ALIGNED'))
    f,d,i=nd('f'),nd('d'),nd('i')
    fn.argtypes=[ctypes.c_int,d,i,ctypes.c_int,ctypes.c_int,ctypes.c_int,i,f];fn.restype=None
    who=np.zeros((h,w),dtype='i');depth=np.full((h,w),np.inf,dtype='f')
    c=scene['camera'];R=basis(c);fx=focal(c,w)
    frame=R@np.array([[fx,0.,0.],[0.,-fx,0.],[-.5*w,-.5*h,-1.]])
    with np.load(root/'meshes.npz',allow_pickle=False) as arrays:
        for m in read(root/'meshes.json'):
            b=bodies[m['body']]
            pts=(arrays[m['key']+'v']@np.array(b['R']).T+(np.array(b['p'])-c['p']))@frame
            faces=arrays[m['key']+'f']
            fn(len(faces),np.ascontiguousarray(pts,dtype='d'),np.ascontiguousarray(faces,dtype='i'),w,h,idx[b['id']],who,depth)
    return who,depth,idx
def rect_bounds(mask):
    y,x=np.nonzero(mask)
    if not len(x):return None
    return np.array([min(x),min(y),max(x)+1,max(y)+1],float)
def zooms(work,root,sc,keys):
    """Render native detail at the same camera and a larger full-frame resolution.
    These are additional analytical views. Never use the input as material."""
    target=root/'focus'
    if not keys:return {}
    if (target/'measurements.json').exists():
        records=read(target/'measurements.json')
        if (set(records)==set(keys) and all(
            (target/(k+'_'+kind+'.png')).is_file() and
            sha(target/(k+'_'+kind+'.png'))==records[k].get(digest)
            for k in keys for kind,digest in [('source','source_sha256'),('candidate','current_sha256')])):
            return records
    w=1760;h=round(w/sc.get('aspect',4/3)/2)*2
    who,depth,ids=body_buffer(root,sc,(w,h))
    entities=by_id(sc);cropinfo={};items={};background=np.array([w,h,w,h],float)
    for k in keys:
        m=work.module(k);group={n:code for n,code in ids.items() if entities[n]['module']==k}
        idxs=np.array(list(group.values()))
        mask=np.isin(who,idxs)
        box=m['box']
        details=m.get('details',{})
        names=[k+'_'+n for n in details if n in m.get('loose',[]) and n not in m.get('primary',[])]
        if names:
            detail_mask=np.isin(who,[idx for name,idx in group.items() if entities[name]['root'] in names])
            rects=np.array([details[n] for n in details if k+'_'+n in names])
            if detail_mask.any():
                box=np.r_[rects[:,:2].min(0),rects[:,2:].max(0)]
                mask=detail_mask
        bounds=rect_bounds(mask)
        ref=np.array(box)*background/1000
        if bounds is None:bounds=ref
        lo=np.minimum(ref[:2],bounds[:2]);hi=np.maximum(ref[2:],bounds[2:])
        margin=np.maximum((hi-lo)*(.44 if names else .11),35 if names else 22)
        lo=np.maximum(lo-margin,[0.,0.]);hi=np.minimum(hi+margin,[w,h])
        extent=hi-lo
        if min(extent)<5:continue
        region=np.r_[lo,hi]/background
        cropinfo[k]=dict(relative=region.tolist(),scale=float(np.clip(1070/max(extent),1,3.2)))
        records=[]
        a=math.radians(m['yaw_deg'])
        mod_to_w=np.array([[math.cos(a),-math.sin(a),0],[math.sin(a),math.cos(a),0],[0,0,1.]])
        basis_m=mod_to_w.T@basis(sc['camera'])
        for name,index in group.items():
            y,x=np.where(who==index)
            if len(x)<8:continue
            xy=np.array([x.min(),y.min(),x.max()+1,y.max()+1])
            vis=(xy-np.tile(lo,2))/np.tile(extent,2)*1000
            z=float(np.median(depth[y,x]))
            records.append(dict(body=name,region_box=np.round(vis,1).tolist(),pixels=int(len(x)),depth=round(z,4)))
        image_file=target/(k+'_source.png')
        target.mkdir(exist_ok=True)
        with Image.open(work.photo) as im:im.crop(tuple(np.round(region*np.tile(im.size,2)).astype(int))).save(image_file)
        center=float(np.median(depth[mask])) if mask.any() else float(np.linalg.norm(np.array(m['origin'])-sc['camera']['p']))
        # Vectors in module space for 100 normalized screen units at depth center.
        px_to_mod=basis_m[:,:2]*[1.,-1.]*(extent/10/focal(sc['camera'],w)*center)
        items[k]=dict(rect_norm_1000=np.round(region*1000,2).tolist(),median_depth=round(center,4),
                        right_100=np.round(px_to_mod[:,0],5).tolist(),down_100=np.round(px_to_mod[:,1],5).tolist(),
                        visible=sorted(records,key=lambda a:-a['pixels'])[:30])
    if not items:return {}
    dump(target/'request.json',cropinfo)
    work.job.process('detail_render',[sys.executable,HERE/'render_crops.py',root],
            extra={'OMP_NUM_THREADS':'28','FORMA_THREADS':'28'},timeout=1250)
    for k in items:
        items[k]['source_sha256']=sha(target/(k+'_source.png'))
        items[k]['current_sha256']=sha(target/(k+'_candidate.png'))
    dump(target/'measurements.json',items)
    work.job.event('detail.measured',modules=list(items),revision=root.name)
    return items
def view_pair(root,k):
    folder=root/'focus'
    return [('Matched SOURCE detail '+k,folder/(k+'_source.png'),1070),
            ('Matched CANDIDATE detail '+k,folder/(k+'_candidate.png'),1070)]
LANDMARK=obj(name=TEXT,body=TEXT,actual_xy=vec(2),desired_xy=vec(2),explanation=TEXT)
SHAPE=obj(main_error=TEXT,landmarks=array(LANDMARK,1,10),near_to_far=TEXT,construction=TEXT,retain=TEXT)
def guidance(work,root,k,diagnostic,issues,attempts):
    note="""This is a precise MATCHED CROP. Both images have the same frame. Body boxes cover VISIBLE pixels from a z-buffer of the rendered geometry; glass is approximated opaque in this measurement. Coordinates within THIS CROP range 0..1000, X right and Y down. right_100 and down_100 are approximate 3D translations in MODULE coordinates corresponding to 100 normalized crop units at the median depth. Use these to diagnose direction and SCALE of each mismatch, including depth and which part must occlude another. Preserve the overall stage placement.
Measurements:\n"""+encode(diagnostic)
    if attempts<2:return note
    q=work.brain.ask('landmarks_'+k,note+"""
A previous full image review flagged a persistent problem. Localize corresponding salient corners, elbow centers, handles, seams, contours and negative spaces as appropriate. Measure visible landmarks in the CANDIDATE versus the SOURCE. Return coordinates [x,y] in 0..1000 of this crop. Include an approximate matching body ID. Study the visible edge profile and overlap relationships carefully. Recommend a specific rest-pose/shape construction with correct widths and occlusions. Explain which parts and links to keep unchanged. Do not invent exact measurements hidden by occlusion. Use concise English, IDs as supplied. Issues:\n"""+encode(issues),view_pair(root,k),SHAPE,effort='high',tokens=7600)
    for mark in q['landmarks']:
        dx,dy=np.subtract(mark['desired_xy'],mark['actual_xy'])/100
        depth=next((p['depth'] for p in diagnostic['visible'] if p['body']==mark['body']),diagnostic['median_depth'])
        delta=(np.array(diagnostic['right_100'])*dx+np.array(diagnostic['down_100'])*dy)*depth/max(.02,diagnostic['median_depth'])
        mark['suggested_module_displacement_m']=delta.round(5).tolist()
    dump(root/'focus'/(k+'_landmarks.json'),q)
    return note+'\nIndependent localized correspondences, approximate not absolute: '+encode(q)+"""
Meet the photo in projection. An independent joint chain may be folded, change the rest configuration at its pivots and transform nearby cladding with it. Do not distort joint centers by warping meshes. Estimate the projected location of the result using right_100/down_100. Favor a compact physical redesign over adding decorative plates to a wrong silhouette. Preserve all movements and a stable center of mass. Use small, unique replacement fragments for coordinates, dimensions and transformations. Do not repeat large sections unchanged."""
