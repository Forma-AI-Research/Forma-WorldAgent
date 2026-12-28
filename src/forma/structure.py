"""Geometric checks independent of the reference camera.

A door's own motion cannot prove a usable compartment. Inspect empty-shell
depth through the opening at the authored stop, on collision solids and on
triangles separately. Inspect moving trays from above. Render diagnostic
views from the same evaluated triangles and poses, with flat inspection light.
"""
from collections import defaultdict
from functools import lru_cache
from itertools import product
import ctypes
import numpy as np
from PIL import Image,ImageColor,ImageDraw
from .common import BASE,read,dump,sha
from .contacts import Boxes
from .clearance import cloud

CORNERS=np.array(list(product([-.5,.5],repeat=3)))
TRIS=np.asarray([[0,1,3],[0,3,2],[4,5,7],[4,7,6],[0,1,5],[0,5,4],[2,3,7],[2,7,6],
                 [0,2,6],[0,6,4],[1,3,7],[1,7,5]],'i')

@lru_cache(None)
def projector():
    fn=ctypes.CDLL(str(BASE/'.runtime/project.so')).project
    def arr(t):return np.ctypeslib.ndpointer(dtype=t,flags=('C_CONTIGUOUS','ALIGNED'))
    fn.argtypes=[ctypes.c_int,arr('d'),arr('i'),ctypes.c_int,ctypes.c_int,ctypes.c_int,arr('i'),arr('f')]
    fn.restype=None
    return fn

def unit(v):return v/max(1e-10,np.linalg.norm(v))
def envelope(geo):
    p=np.vstack([v for v,_,_ in geo])
    return p.min(0),p.max(0)
def rotate(geo,R,origin=0.):
    return [((v-origin)@R,f,c) for v,f,c in geo]

def raster(geo,lo,hi,w,h):
    """Nearest orthographic depth, in metres. Inverse homogeneous z
    makes linear height interpolate exactly inside the projective rasterizer."""
    draw=projector()
    depth=np.full((h,w),np.inf,'f');index=np.zeros((h,w),'i')
    scale=np.array([w,h])/np.maximum(hi[:2]-lo[:2],1e-6)
    K=1.-lo[2]
    for i,(v,f,c) in enumerate(geo,1):
        # From +Z towards -Z in this oriented projection frame.
        div=K+v[:,2]
        z=1./np.maximum(div,.001)
        xy=(v[:,:2]-lo[:2])*scale
        xy[:,1]=h-xy[:,1]
        pts=np.column_stack((xy*z[:,None],z))
        draw(len(f),np.ascontiguousarray(pts,'d'),np.ascontiguousarray(f,'i'),w,h,i,index,depth)
    return np.where(index>0,1./depth-K,np.nan),index

def picture(geo,direction,up,size,framing=None):
    z=unit(np.asarray(direction,float));x=unit(np.cross(up,z));y=np.cross(z,x)
    basis=np.column_stack((x,y,z))
    g=rotate(geo,basis)
    lo,hi=envelope(rotate(framing,basis) if framing else g)
    w,h=size
    pix=max((hi[0]-lo[0])/w,(hi[1]-lo[1])/h)*1.13
    center=.5*(lo[:2]+hi[:2]);span=np.array([w,h])*pix
    lo[:2],hi[:2]=center-span*.5,center+span*.5
    dep,index=raster(g,lo,hi,w,h)
    rgb=np.array([(234,237,239)]+[ImageColor.getrgb(c) for v,f,c in g],float)[index]
    gy,gx=np.gradient(np.nan_to_num(dep),max(pix,.0001))
    shade=(.82+.33*gx+.47*gy)/np.sqrt(1+gx*gx+gy*gy)
    gain=.42+.68*np.clip(shade,0,1)
    out=np.where((index>0)[:,:,None],rgb*gain[:,:,None]+7,rgb)
    return Image.fromarray(np.uint8(np.clip(out,0,255)))

class Meshes:
    def __init__(self,sc,root):
        self.boxes=Boxes(sc)
        self.parts=defaultdict(list)
        self.cache={}
        colors={m['name']:m['color'] for m in sc['palette']}
        for m in read(root/'meshes.json'):
            self.parts[m['body']].append((m['key'],colors.get(m['mat'],'#888888')))
        self.arrays=np.load(root/'meshes.npz',allow_pickle=False)
    def geo(self,k,physical=False,poses=None):
        b=self.boxes.items[k]
        if poses is None:poses=self.boxes.poses
        row=poses[self.boxes.ix[k]]
        if (k,physical) not in self.cache:
            if physical:
                geo=[((CORNERS*s['s'])@np.array(s['R']).T+s['c'],TRIS,'#8899aa') for s in b['shapes']]
            else:geo=[(self.arrays[key+'v'],self.arrays[key+'f'],color) for key,color in self.parts[k]]
            self.cache[k,physical]=geo
        return [(v@row[3:].reshape(3,3).T+row[:3],f,c) for v,f,c in self.cache[k,physical]]
    def opened(self,k):
        poses=self.boxes.poses.copy()
        for name in [*self.boxes.items[k]['joint']['requires'],k]:
            j=self.boxes.items[name]['joint']
            self.boxes.setpose(poses,name,max((j['low'],j['high']),key=abs))
        return poses

def access_frame(mesh,key):
    b=mesh.boxes.items[key];parent=b['joint']['parent']
    main=max(b['shapes'],key=lambda s:np.prod(sorted(s['s'])[-2:]))
    normal=(np.array(b['R'])@main['R'])[:,np.argmin(main['s'])]
    a,z=envelope(mesh.geo(parent,True))
    lo,hi=envelope(mesh.geo(key,True))
    if (lo+hi-a-z)@normal<0:normal=-normal
    up=np.array([0.,0.,1.]) if abs(normal[2])<.88 else np.array([0.,1.,0.])
    x=unit(np.cross(up,normal));y=np.cross(normal,x)
    return np.column_stack((x,y,normal))

def profile(depth):
    """Measurements, not a test of intended function or certified capacity."""
    good=depth[np.isfinite(depth)]
    return dict(hit_pct=round(100*good.size/depth.size,1),
                p10_p50_p90_mm=np.round(1000*np.percentile(good,[10,50,90]),1).tolist() if good.size else [])

def chamber(parent,closed,opened,R):
    lo,hi=envelope(rotate(closed,R))
    frame=rotate(parent,R)
    # Measure depths from the inside of the front before opening it.
    # Values may be negative where a handle or swung leaf remains in view.
    bounds=rotate(parent+opened,R)
    lo[2],panel_z=envelope(bounds)[0][2],lo[2]
    hi[2]=envelope(bounds)[1][2]
    depth,_=raster(bounds,lo,hi,84,84)
    return dict(panel_wh_mm=np.round((hi-lo)[:2]*1000,1).tolist(),
                shell_depth_mm=round(float(panel_z-envelope(frame)[0][2])*1000,1),
                from_panel=profile(panel_z-depth))

def tray(geometry,R):
    g=rotate(geometry,R)
    lo,hi=envelope(g)
    depth,_=raster(g,lo,hi,120,120)
    return dict(moving_whd_mm=np.round((hi-lo)[[0,2,1]]*1000,1).tolist(),
                from_top_center=profile(hi[2]-depth[24:96,24:96]),from_top_all=profile(hi[2]-depth))

def clear_rect(a):
    # Largest all-clear sampled rectangle. It is a geometric observation,
    # independent from object usability judgments and simulation.
    heights=np.zeros(a.shape[1]+1,dtype=int);best=(0,0,0,0,0)
    for i,row in enumerate(a):
        heights[:-1]=(heights[:-1]+1)*row
        stack=[]
        for j,high in enumerate(heights):
            start=j
            while stack and stack[-1][1]>high:
                start,n=stack.pop()
                best=max(best,((j-start)*n,start,i+1-n,j,i+1))
            if not stack or stack[-1][1]<high:stack.append((start,high))
    return best

def straight_access(mesh,parent,leaf,R,poses,from_top=False):
    """An axial free-space estimate. Real operation may involve curved paths,
    moving bins or removing contents and must be judged in context."""
    lo,hi=envelope(rotate(mesh.geo(leaf,True,poses if from_top else None),R))
    width,height=(hi-lo)[:2];panel=lo[2]
    if from_top:
        # The open drawer may remain partly under a fixed top. Only count
        # samples over the moving part, down from its observed upper edge.
        visual=envelope(rotate(mesh.geo(leaf,False,poses),R))
        panel=min(hi[2],visual[1][2])
    layers=[];own_layers=[]
    for solid in (True,False):
        family=[item for key,b in mesh.boxes.items.items() if b['root']==parent for item in mesh.geo(key,solid,poses)]
        g=rotate(family,R)
        base,top=envelope(g)
        depth,_=raster(g,np.r_[lo[:2],base[2]],np.r_[hi[:2],top[2]],128,96)
        if from_top:
            own=rotate(mesh.geo(leaf,solid,poses),R)
            support,_=raster(own,np.r_[lo[:2],base[2]],np.r_[hi[:2],top[2]],128,96)
            own_layers.append(panel-support)
            depth=np.where(np.isfinite(support),depth,np.nan)
        layers.append(panel-depth)
    def sample(pair):
        span=sample_box(np.minimum(*pair),width,height)
        return [span[0],span[2],span[1]] if span is not None and from_top else span
    return (sample(layers),sample(own_layers)) if from_top else sample(layers)

def sample_box(d,width,height):
    """Report one continuous sampled prism. Include sparse depth levels:
    a few ribs at the bottom can split a naive quantile-only rectangle."""
    usable=d[np.isfinite(d)&(d>0)]
    if not len(usable):return None
    # Search every distinct millimetre band, pruning by the upper bound
    # (shallower rectangle area) * (deepest remaining sample). A sparse
    # curved part can otherwise hide the broad flat surface just behind it.
    good=np.isfinite(d)&(d>0)
    codes=np.floor(np.where(good,d*1000.,-1.)).astype(np.int64)
    levels=np.unique(codes[good])
    best=0.;span=None
    def visit(i):
        nonlocal best,span
        area,x,y,u,v=clear_rect(codes>=levels[i])
        if area:
            depth=float(d[y:v,x:u].min())
            if area*depth>best:
                best=area*depth
                span=np.round(np.array([(u-x)*width/d.shape[1],
                                        (v-y)*height/d.shape[0],depth])*1000,1).tolist()
        return area
    area=visit(0)
    if len(levels)>1:visit(len(levels)-1)
    stack=[(1,len(levels)-2,area)]
    while stack:
        lo,hi,max_area=stack.pop()
        if lo>hi or max_area*(levels[hi]+1)*.001<=best:continue
        mid=(lo+hi)//2
        area=visit(mid)
        stack.extend(((lo,mid-1,max_area),(mid+1,hi,area)))
    return span

def view_axes(mesh,key,drawer,poses):
    if drawer:
        joint=mesh.boxes.items[key]['joint']
        travel=max((joint['low'],joint['high']),key=abs)
        y=np.asarray(mesh.boxes.items[joint['parent']]['R'])@joint['axis']
        if travel>0:y=-y
        z=np.array([0.,0.,1.]);x=unit(np.cross(y,z))
        R=np.column_stack((x,np.cross(z,x),z))
        return R,R@[.48,-1.,1.22],z
    R=access_frame(mesh,key)
    closed=envelope(mesh.geo(key,True));opened=envelope(mesh.geo(key,True,poses))
    toward=(np.add(*opened)-np.add(*closed))@R[:,0]
    return R,R@[-.22 if toward>0 else .22,.22,1.],R[:,1]

def branch_check(bodies,m):
    rows=[];prior=[]
    for part in m.get('structures',[]):
        tag=part['name'];carrier=m['id']+'_'+part['parent']
        xyz=[];n=0;contacts=0
        for b in bodies:
            if b['root']!=carrier:continue
            vis=[v for v in b['vis'] if v.get('piece')==tag and v['t']!='text']
            if vis:
                n+=len(vis)
                xyz.extend(cloud({'id':b['id'],'shapes':[],'vis':vis})@np.asarray(b['R']).T+b['p'])
            contacts+=sum(v.get('piece')==tag for v in b['shapes'])
        ok=False;span=[];center=[]
        if xyz:
            low,high=np.min(xyz,0),np.max(xyz,0)
            span=(high-low).round(5).tolist();center=((low+high)*.5).round(5).tolist()
            duplicate=any(np.allclose([low,high],q,atol=.0015,rtol=.012) for q in prior)
            prior.append([low,high])
            ok=bool(not duplicate and max(span)>.014 and contacts>0)
        rows.append(dict(id=carrier,piece=tag,basis=part['basis'],description=part['description'],
                         elements=n,colliders=contacts,center=center,span=span,passed=ok))
    return rows

def inspect(sc,root,modules,illustrate=False):
    rows=[];errors=defaultdict(list);branches=[];views=[]
    mesh=Meshes(sc,root)
    try:
        for m in modules:
            group=m['id']
            parts=branch_check(sc['bodies'],m)
            branches.extend(parts)
            for p in parts:
                if not p['passed']:
                    errors[group].append('Missing, coincident or ungraspable branch '+p['piece']+' on '+p['id']+
                        '. Use the returned frame of part(body,name) for geometry AND proxy; preserve full branch. '+p['description'])
            if illustrate:
                for parent in dict.fromkeys(p['id'] for p in parts):
                    geo=[g for k,b in mesh.boxes.items.items() if b['root']==parent for g in mesh.geo(k)]
                    if not geo:continue
                    R=np.array(mesh.boxes.items[parent]['R'])
                    for i,d in enumerate(([.70,-1.,.33],[-.7,1.,.42])):
                        views.append((parent+(' / A' if not i else ' / B'),geo,R@d,[0,0,1],0))
            for a in m.get('actions',[]):
                if a['role']=='swivel':continue
                k=group+'_'+a['child'];parent=group+'_'+a['parent']
                if not all(u in mesh.boxes.items for u in (k,parent)) or not mesh.boxes.items[k]['joint']:
                    errors[group].append('missing working access '+k)
                    continue
                row=dict(id=k,role=a['role'],parent=parent,
                         requires=list(mesh.boxes.items[k]['joint'].get('requires',[])))
                drawer=a['role'] in ('drawer','bin')
                try:
                    poses=mesh.opened(k)
                    R,direction,up=view_axes(mesh,k,drawer,poses)
                    for kind,physical in (('collision',True),('mesh',False)):
                        opened=mesh.geo(k,physical,poses)
                        row[kind]=(tray(opened,R) if drawer else
                            chamber(mesh.geo(parent,physical),mesh.geo(k,physical),opened,R))
                    if drawer:
                        row['top_access_whd_mm'],row['tray_whd_mm']=straight_access(mesh,parent,k,R,poses,from_top=True)
                    else:
                        row['sample_corridor_whd_mm']=straight_access(mesh,parent,k,R,poses)
                    if illustrate:
                        # Show fittings, stationary interior and actual open pose.
                        # Suppress unrelated attached leaves only when inspecting
                        # the empty shell in the quantitative measurement above.
                        g=[v for u,b in mesh.boxes.items.items() if b['root']==parent for v in mesh.geo(u,False,poses)]
                        views.append((k+' / open',g,direction,up,2))
                except (KeyError,ValueError,IndexError) as exc:
                    row.update(error=str(exc)[:120])
                rows.append(row)
    finally:mesh.arrays.close()
    # This relates access paths. An outer leaf may expose both storage
    # and other mechanisms. Never equate a gap ahead of them with capacity.
    for row in rows:
        row['reveals']=[other['id'] for other in rows if row['id'] in other['requires']]
    report=dict(passed=not errors,openings=rows,structures=branches,errors=dict(errors),
                interpretation='Depth projections are measurements only. Infer usability from the purpose of each object.',
                hypotheses=[p for m in modules for p in m.get('interiors',[])])
    if illustrate and views:
        # Show distinct parent containers first. Keep all measurements in JSON.
        chosen=[];seen=set()
        for label,g,d,up,priority in sorted(views,key=lambda v:v[-1]):
            parent=next((r['parent'] for r in rows if label.startswith(r['id']+' /')),label)
            role=next((r['role'] for r in rows if label.startswith(r['id']+' /')),None)
            tag=parent,priority,role
            if tag in seen:continue
            seen.add(tag);chosen.append((label,g,d,up))
            if len(chosen)==12:break
        tiles=3 if len(chosen)>2 else len(chosen)
        out=Image.new('RGB',(tiles*440,365*((len(chosen)+tiles-1)//tiles)),'white')
        draw=ImageDraw.Draw(out)
        for i,(label,g,d,up) in enumerate(chosen):
            x,y=i%tiles*440,i//tiles*365
            out.paste(picture(g,d,up,(438,336)),(x,y))
            draw.text((x+9,y+341),label,fill='#18333d',font_size=17)
        out.save(root/'inspection.png')
        report['views']=[r[0] for r in chosen]
        report['inspection_sha256']=sha(root/'inspection.png')
    dump(root/'structure.json',report)
    return report
