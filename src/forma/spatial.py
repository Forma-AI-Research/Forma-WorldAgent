"""Photo constraints in the existing world and object-local coordinate systems."""
import re
import numpy as np
from scipy.optimize import least_squares
from .fitting import WALLS,turn
from .optics import project
from .common import encode

SURVEY="""
Give EVERY independently graspable repeated item an individual ID. Use compact indexed IDs for a row, preserve order and count across shelves and partial views. Do not replace some members by a static texture or geometry of the carrier. Distinguish standalone passage assemblies from furniture access panels. Include a real jamb and moving leaf when a passage is visible. Identify its structural host, including side walls and partitions, not just the apparent plane of an already open leaf. Preserve photograph borders, depth order, full silhouettes and natural truncations.
"""
LAYOUT="""
Use the contact plane behind mounted items for wall assignment. Identify operating faces from handles, recesses, feet and exposed sides. Never rotate a working front into a wall to fit its visible side. Measure left/right border fragments at their true normalized coordinates, and use uncropped subjects across the full field to constrain the camera. Use a small physically plausible rear gap for furniture against a wall.
"""
REVIEW="""
Check all four borders against the original and compare each object's exposed face, working side and support. In bindings list each subject with a meaningful relationship. kind=opening for real architectural passages only (not furniture), mounted for attached items, against for near-wall furniture, independent otherwise. For doorways identify the wall carrying the frame, not the angle of the moving leaf. If the wall is uncertain use the best evidenced room side, or host partition for a real interior partition. Provide short visible face evidence, host as exact supporting group id if any, otherwise empty. Use edits to correct front/back yaw or box errors. In series list visually countable runs of individually movable items with shared form; give count across all rows of the same kind, existing exact loose names already included, a short unique stem for any missing instances and a concise row layout. Do not count attached decoration. Use empty arrays if absent.
"""
INSPECT="""
Perform a second pass on horizontal and vertical frame borders, support planes, attachment gaps and outward-facing surfaces. For each access panel check mounting points relative to the edges, correspondence across split panels and motion in its open pose. Distinguish unsupported objects from partial occlusion. Look for repeated independent items that appear fused. For wide surfaces independently inspect texture frequency, direction, reflectance, depth of seams, contact shadows and low-frequency light gradients. Distinguish albedo from illumination; use palette edits for color-only errors and give structural fixes for missing detail. Use only evidence corroborated by the images.
"""

def interpret(plan,review):
    mods={m['id']:m for m in plan['modules'][1:]}
    for x in review.get('bindings',[]):
        k=x['id']
        if k not in mods:continue
        m=mods[k];kind=x['kind'];side=x['side'];provider=x['host']
        m['face_evidence']=x['face'][:200]
        if provider in mods and provider!=k:
            m.setdefault('relations',[]).append(dict(provider=provider,kind='support'))
        if kind=='against' and m.get('divider_side'):
            continue
        if kind in ('opening','mounted','against'):
            if side in WALLS:
                m.update(wall=side,yaw_deg=WALLS[side])
            elif kind=='opening' and m['wall']=='free' and provider not in mods:
                a=m['origin'];W,D=plan['room'][:2]
                side=min(zip([a[0],W-a[0],a[1],D-a[1]],['left','right','front','back']))[1]
                m.update(wall=side,yaw_deg=WALLS[side])
            if m['wall'] in WALLS:
                m['binding']=kind
                if kind=='opening':
                    m['ground']=True;m['origin'][2]=0.
                    m['wall_gap']=.002
                elif kind=='mounted':m['wall_gap']=min(.009,m['wall_gap'])
                else:m['wall_gap']=min(.09,m['wall_gap'])
    for m in mods.values():
        if m['wall'] in WALLS and 'binding' not in m and m['wall_gap']<.10:
            m['binding']='against' if m.get('ground') else 'mounted'
    for r in review.get('series',[]):
        if r['id'] not in mods or r['count']<2:continue
        m=mods[r['id']]
        # Only extend observed series with a valid mapping to the item list.
        ids=list(dict.fromkeys(n for n in r['members'] if n in m['loose']))
        stem=re.sub('[^A-Za-z]','',r['stem'])[:7] or 'piece'
        if not ids:
            ids=[n for n in m['loose'] if re.fullmatch(stem+r'\d+',n,re.I)]
        if not ids or len(ids)>=r['count'] or r['count']>96:continue
        used=set(m['loose']+m['installed']);i=1
        while len(ids)<r['count']:
            n=stem+str(i).zfill(2);i+=1
            if n in used:continue
            used.add(n);m['loose'].append(n);ids.append(n)
        m['min_free']=len(m['loose'])
        m.setdefault('series',[]).append(dict(members=ids,layout=r['layout'][:180]))

def bind(plan):
    room=plan['room']
    for m in plan['modules'][1:]:
        if m.get('binding') not in ('opening','mounted','against'):continue
        wall=m['wall']
        if wall not in WALLS:continue
        axis=int(wall in ('front','back'));along=1-axis
        gap=m['wall_gap']+m['size'][1]*.5
        m['origin'][axis]=round(room[axis]-gap if wall in ('right','back') else gap,6)
        if m['binding']!='opening':continue
        span=room[along];radius=min(m['size'][0]*.5,span/2)
        center=float(np.clip(m['origin'][along],radius,span-radius))
        m['origin'][along]=center
        uv=[(center-radius)/span,0.,(center+radius)/span,min(1.,m['size'][2]/room[2])]
        entry=dict(side=wall,uv=uv,evidence='Planned passage frame '+m['id'])
        aps=plan['enclosure'].setdefault('apertures',[])
        for ix,ap in enumerate(aps):
            if ap['side']==wall and min(ap['uv'][1::2])<.12 and abs(np.mean(ap['uv'][::2])*span-center)<radius:
                aps[ix]=entry;break
        else:aps.append(entry)
        m['opening']=entry

def brief(plan,m):
    if not plan.get('v08'):return ''
    if m['id']=='shell':
        frames=[x['opening'] for x in plan['modules'] if 'opening' in x]
        dividers=[{k:x[k] for k in ('id','origin','size','divider_side')} for x in plan['modules'] if 'divider_side' in x]
        note=''
        if dividers:
            note='\nInterior partitions, in world coordinates: '+encode(dividers)+'. Preserve the near wall just behind each marked group. Keep a clear margin from its back face. Leave adjacent sightlines into the deeper room open. The partition is inside the room, separate from its outer perimeter.'
        return note+'\nWall openings shared with other authors: '+encode(frames)+'. Split the host wall and its collision shapes around each opening. Jamb and moving leaf belong to the other assembly. Preserve material registration across panels. Match texture scale, localized highlights, indirect light and contact shadows.'
    meta={k:m[k] for k in ('wall','binding','yaw_deg','face_evidence','opening','series')if k in m}
    return '\nMount and facing evidence '+encode(meta)+""". Local working front is -Y. Back of an attached body reaches +d/2. Form all accessories on the correct carrier frame. Derive local fastener coordinates from the actual panel edges and pivot; both end mounts must contact it throughout the full motion. Check orientation after world rotation. A passage needs a jamb spanning the host aperture, a clear threshold and a leaf swinging toward usable space. For counted sets use a compact loop over the exact declared loose IDs in every row, each with its own body, collision and support. Preserve spaces for extraction. Match grain direction, roughness, relief, local contrast and physical size of texture features."""

def wall_target(m,rows,room):
    if m.get('binding') not in ('opening','mounted','against') or m['wall'] not in WALLS:return None
    axis=int(m['wall'] in ('front','back'));near=m['wall'] in ('left','front')
    # Rest geometry only. Do not push a carrier away from a wall for its open sweep.
    primary={m['id']+'_'+n for n in m['primary']}
    fixed=[r for r in rows if not r[3] and r[4] in primary] or [r for r in rows if not r[3]]
    if not fixed:return None
    sign=-1 if near else 1
    edge=max(sign*c[axis]+(abs(U)@r[:2])[axis] for c,r,U,_,_ in fixed)
    gap=m['wall_gap']
    want=sign*((0 if near else room[axis])-gap-edge)
    return axis,float(want)

def register(plan,sc):
    """Conservative camera refinement against unbounded silhouettes. Border contacts are one-sided."""
    from .clearance import cloud
    camera=plan['camera'];aspect=plan['aspect']
    points=[];goals=[];weights=[];names=[]
    for m in plan['modules'][1:]:
        roots={m['id']+'_'+n for n in m['primary']}
        bodies=[b for b in sc['bodies'] if b['root'] in roots]
        if not bodies:continue
        pts=np.vstack([cloud(b)@np.asarray(b['R']).T+b['p'] for b in bodies])
        if len(pts)>750:
            axes=np.asarray([[x,y,z]for x in (-1,0,1)for y in (-1,0,1)for z in (-1,0,1)])
            pts=pts[np.unique(np.r_[np.argmax(pts@axes.T,axis=0),np.linspace(0,len(pts)-1,380).astype(int)])]
        uv,d=project(camera,pts,(1000.,1000./aspect))
        if min(d)<.12:continue
        points.append(pts);goals.append(m['box']);names.append(m['id'])
        weights.append(1.25 if m.get('surface') else (.65 if m.get('profile')=='irregular' else 1.))
    if len(points)<3:return dict(used=False,reason='insufficient anchors')
    target=np.asarray(goals,float);weights=np.array(weights)[:,None]
    border=np.c_[target[:,:2]<=12,target[:,2:]>=988]
    def cam(x):
        position=list(camera['p'])
        position[2]+=float(x[3])
        return dict(camera,p=position,yaw_deg=camera['yaw_deg']+float(x[0]),down_deg=camera['down_deg']+float(x[1]),hfov=camera['hfov']+float(x[2]))
    def residual(x):
        boxes=[]
        for cloud_pts in points:
            uv,d=project(cam(x),cloud_pts,(1000.,1000./aspect))
            uv=uv*[1,aspect]
            boxes.append(np.r_[uv.min(0),uv.max(0)])
        delta=np.asarray(boxes)-target
        outside=np.c_[delta[:,:2]<0,delta[:,2:]>0]
        delta[border & outside]=0.
        return delta
    def loss(x):
        delta=residual(x)
        return np.r_[(delta*weights).ravel(),np.asarray(x)*[11,12,8,210]]
    start=np.zeros(4)
    lo=np.maximum([-4,-3,-8],np.array([-359.99,-44.99,23.01])-[camera[k] for k in ('yaw_deg','down_deg','hfov')])
    hi=np.minimum([4,3,8],np.array([359.99,85.99,131.99])-[camera[k] for k in ('yaw_deg','down_deg','hfov')])
    height=camera['p'][2]
    lo=np.r_[lo,max(-.18,.15-height)]
    hi=np.r_[hi,min(.18,plan['room'][2]-.15-height)]
    if np.any(lo>=0) or np.any(hi<=0):return dict(used=False,reason='prior at limits')
    step=least_squares(loss,start,bounds=(lo,hi),loss='soft_l1',f_scale=28,max_nfev=14).x
    before=abs(residual(start));after=abs(residual(step))
    err=lambda a:float(np.mean(np.minimum(a,145)*weights))
    good=err(before)-err(after)>1.0 and np.median(after.mean(1)-before.mean(1))<0 and np.max(after.mean(1)-before.mean(1))<24
    if good:plan['camera']=cam(step)
    return dict(used=bool(good),change_deg=step[:3].round(4).tolist(),height_change_m=round(float(step[3]),5),before=err(before),trial=err(after),modules=names)
