"""Large-area appearance diagnostics in the registration of each actual render.

No pixel from the photo enters a texture. An ID/depth map localises the fitted
shell. Use robust statistics inside eroded masks and let the reviewer discount
occlusion, different visibility and mistakes in registration.
"""
import cv2
import numpy as np
from PIL import Image,ImageDraw
from .common import dump,read,sha,encode
from .focus import body_buffer
from .criteria import FIELD_TARGETS as TARGET
from .optics import basis,focal
from .brain import obj,INT,TEXT,BOOL

FIELDS=('floor','walls','overhead','illumination')
FIELD=obj(visible=BOOL,score=INT,evidence=TEXT,fix=TEXT)

ARCH=obj(**{k:FIELD for k in FIELDS})

def shell_masks(sc,root,w,h,recess,plan=None):
    who,depth,ids=body_buffer(root,sc,(w,h))
    if plan:
        from .visibility import visibility
        dump(root/'visibility.json',visibility(who,ids,sc['bodies'],plan['modules']))
    mask=np.isin(who,[ids[b['id']] for b in sc['bodies'] if b['module']=='shell'])
    y,x=np.where(mask)
    c=sc['camera'];f=focal(c,w)
    rays=np.column_stack(((x+.5-w/2)/f,(h/2-y-.5)/f,-np.ones_like(x)))
    points=depth[y,x,None]*(rays@basis(c).T)+c['p']
    ground=points[:,2]<.025
    wall_dist=np.minimum(points[:,:2],np.asarray(sc['room'][:2])-points[:,:2]).min(1)
    high=(points[:,2]>=sc['room'][2]-max(.16,recess+.12)) & (
        (wall_dist>.035) | (points[:,2]>=sc['room'][2]-.012))
    from .light_observation import overhead_band,overhead_emitters
    band=overhead_band(sc)
    high|=overhead_emitters(sc,points,wall_dist,recess)
    if band:
        # Include overhead services below a recessed structural cap.
        high |= (points[:,2]>=band-.004)|((wall_dist>.05)&(points[:,2]>=band-.08*band))
    frame=np.zeros((h,w),np.uint8)
    frame[y,x]=np.where(ground,1,np.where(high,3,2))
    return dict(floor=frame==1,walls=frame==2,overhead=frame==3)

def read_rgb(path,wh):
    with Image.open(path) as im:
        return np.asarray(im.convert('RGB').resize(wh,Image.Resampling.LANCZOS))

def stats(rgb,mask):
    a=rgb.astype('f')
    gray=cv2.cvtColor(a,cv2.COLOR_RGB2GRAY)
    grain=np.abs(gray-cv2.GaussianBlur(gray,(0,0),1.4))
    tone=cv2.GaussianBlur(gray,(0,0),11.)
    return dict(median_rgb=np.round(np.median(a[mask],axis=0),1).tolist(),
                luma10_50_90=np.round(np.percentile(tone[mask],[10,50,90]),1).tolist(),
                fine50_95=np.round(np.percentile(grain[mask],[50,95]),2).tolist(),
                edge_pct=round(float((grain[mask]>4.).mean())*100,2))

def compare(photo,root,sc,plan):
    w=1152;h=int(round(w/sc['aspect']))
    masks=shell_masks(sc,root,w,h,plan.get('recess',0),plan)
    original=read_rgb(photo,(w,h));candidate=read_rgb(root/'reference.png',(w,h))
    from .field_control import principal,sheet_joint
    carriers=principal(sc)
    fields={};panels=[]
    for name,binary in masks.items():
        m=cv2.erode(binary.astype('uint8'),np.ones((9,9),np.uint8))>0
        if m.mean()<.003:continue
        dist=cv2.distanceTransform(m.astype('uint8'),cv2.DIST_L2,3)
        _,_,_,peak=cv2.minMaxLoc(dist)
        dx=min(192,max(110,int(dist.max()*1.38)))
        dy=min(98,dx//2)
        x=int(np.clip(peak[0],dx,w-dx));y=int(np.clip(peak[1],dy,h-dy))
        source,render=[stats(pic,m) for pic in (original,candidate)]
        fields[name]=dict(frame_pct=round(100*float(m.mean()),2),source=source,render=render,
            rgb_error=np.round(np.subtract(render['median_rgb'],source['median_rgb']),2).tolist())
        if name=='overhead':
            from .light_observation import strokes_in_zone
            fields[name]['highlight_strokes']=dict(photo=strokes_in_zone(original,binary),
                                                    render=strokes_in_zone(candidate,binary))
        if name in carriers:
            material=carriers[name]
            fields[name]['carrier']=material['name']
            if name=='floor' and material['kind']=='seamed':
                joint=sheet_joint(original,binary,sc)
                if joint:fields[name]['joint']=joint
        box=[max(0,x-dx),max(0,y-dy),min(w,x+dx),min(h,y+dy)]
        panel=Image.new('RGB',(850,243),'white')
        for idx,pic in enumerate((original,candidate)):
            tile=Image.fromarray(pic).crop(box)
            tile.thumbnail((417,205))
            panel.paste(tile,(idx*425+4+(416-tile.width)//2,32))
            ImageDraw.Draw(panel).text((idx*425+9,5),name+(' / render' if idx else ' / photo'),font_size=17,fill='#283c40')
        panels.append(panel)
    frame=dict(fields=fields)
    if panels:
        board=Image.new('RGB',(850,243*len(panels)),'white')
        for i,p in enumerate(panels):board.paste(p,(0,243*i))
        board.save(root/'surface_pairs.png')
        frame['pairs_sha256']=sha(root/'surface_pairs.png')
    dump(root/'surface_check.json',frame)
    return fields

def brief(root,pics,work,sc):
    fields=compare(work.photo,root,sc,work.plan)
    for label,name,size in [('Paired, registered broad areas. Left photograph, right actual render.','surface_pairs.png',880),
          ('Opened poses and opposite-side inspection. Isolated subassemblies, diagnostic flat colors ONLY.','inspection.png',1450)]:
        if (root/name).exists():pics.append((label,root/name,size))
    checks=read(root/'structure.json')
    visible=read(root/'visibility.json')
    from .local_details import review_views
    review_views(root,work.photo,visible,pics)
    obscured=[[name,key,t['target']] for name,row in visible.items() for key,t in row.items() if not t['pixels']]
    bodies=[]
    for p in checks['hypotheses']:
        ids=[p['module']+'_'+c for c in p['children']]
        members=[a for a in checks['openings'] if a['id'] in ids]
        # Include one set per distinct design. Additional measurements are
        # retained in the delivered structural evidence.
        detail=members[:1]
        if len(members)>1:
            def depth(a):
                row=a.get('collision',{})
                return row.get('from_panel',row.get('from_top_center',{})).get('p10_p50_p90_mm',[])
            extreme=min(members,key=depth)
            if extreme not in detail:detail.append(extreme)
        def compact(a):
            def measure(kind):
                r=a.get(kind,{})
                return r.get('from_panel',r.get('from_top_center',{})).get('p10_p50_p90_mm',[])
            return [a['id'],a['role'],measure('mesh'),measure('collision'),a.get('sample_corridor_whd_mm',[a.get('tray_whd_mm'),a.get('top_access_whd_mm')]),a.get('requires',[]),a.get('reveals',[])]
        bodies.append([p,[compact(a) for a in detail]])
    return """
Assess the large visual fields individually against the original. Even with the right camera, a wrong floor pattern, gap scale, ceiling silhouette, finish, spatial contrast or illumination gradient affects much of the frame. Score 90+ for close facsimiles, 80 for a recognizable but appreciably different finish or light field, below 75 for fundamentally different surfaces. State visible=false only if the reference lacks that field. Judge hue, scale, variance, edges, gloss, shadows, bounce, light sources and transitions, not just average brightness. Give a specific structural or material fix, concise English <=40 characters for each field. Do not penalize intentional inspection lighting in isolated views. Candidate masks give approximate diagnostics (0..255, fine = absolute high-pass, luma = blurred luminance, edge_pct = fine>4). Discount mask/registration errors.
"""+encode(fields)+'\nObjects with zero frontmost pixels: [owner,part,target]. Check occlusion, placement and importance before labeling any omission. '+encode(obscured)+"""
Inspect physical completeness around the back and after opening. Use common sense and the likely real construction of each object to assess exposed interior, any capacity, clearance, hidden structure and paired endpoints. The following hypotheses are estimates from one view. Independently challenge unsupported assumptions. An opening may reveal a mechanism or a passage rather than a container. Require functional space only when the real object plausibly accepts something. Samples [id,role,visual mm p10/50/90,collision mm p10/50/90,axial clear W/H/D mm if measurable, first operate, reveals] look into housing or down into the moving tray. For drawer/bin actions the final entry is TWO triples: the moving part by itself, then the region accessible vertically at full extension, each [width, vertical interval from rim, front-back extent]. A higher overhang may limit a vertical path without impeding angled access. Otherwise it is the frontal path. Both include shelves and neighboring leaves on this carrier. It is one straight path only. Objects can turn or be removed. Where a cover reveals inner mechanisms, judge the normal sequence of actions. An air gap in front of a tray need not be a storage location. A null path alone proves nothing. Never infer certified capacity. Negative values indicate protrusion. Check both collision and visible geometry. Report credible functional contradictions with ID and remedy in findings, major for a functionally unusable device or missing major branch. Include a short verdict for each group of like openings in opened (use module id and local parent, include plausible space in English if meaningful, state uncertainty). Do not invent exact specifications.
Plans and measurements """+encode(bodies)+'\nBranch inventory and geometry '+encode(checks['structures'])

def assess(rev):
    active=[];failed=[]
    for name,r in rev['fields'].items():
        if not r['visible'] and name!='illumination':continue
        active.append(r['score'])
        if r['score']<TARGET[name]:
            failed.append(name)
            rev['findings'].append(dict(module='shell',severity='major',
                evidence=name+' '+r['evidence'],fix=r['fix'],field=name))
    rev['field_mean']=round(float(np.mean(active)),2) if active else 0.
    rev['below_target']=failed
    rev['passed']=bool(rev['passed'] and not failed)
