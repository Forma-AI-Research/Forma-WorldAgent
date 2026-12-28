"""Independent render reviews. No reference pixels are used as scene assets."""
from pathlib import Path
from PIL import Image,ImageOps
import numpy as np
from .brain import array,obj,enum,vec,NUM,TEXT,INT,BOOL
from .planning import AXES,CAM,check_camera,approved,crop
from .common import dump,encode,sha,require,read
from .assembly import summary
from .surfaces import bake
from .common import BASE,HERE
from .workshop import compact_bounds
from . import field_review,coordination,replanning,feedback
from .criteria import visual_criteria
from .focus import zooms,view_pair,guidance

SCORES=('layout','viewpoint','structure','details','materials','lighting')
REVIEW=obj(scores=obj(**{s:INT for s in SCORES}),summary=TEXT,
           findings=array(obj(module=TEXT,severity=enum('critical','major','minor'),evidence=TEXT,fix=TEXT),0,15),
           regions=array(obj(box=vec(4),reason=TEXT),0,4),
           camera=CAM,exposure=NUM,change_camera=BOOL,change_exposure=BOOL,
           palette_edits=array(obj(material=TEXT,color=TEXT,roughness=NUM,metallic=NUM),0,12))
PLACEMENT=obj(id=TEXT,dx=NUM,dy=NUM,yaw_deg=NUM)
PROGRAM_REVIEW=obj(**REVIEW['properties'],moves=array(PLACEMENT,0,12))
ACTIONABLE=dict(PROGRAM_REVIEW['properties'])
ACTIONABLE['findings']=array(obj(module=TEXT,target=TEXT,metric=enum(*feedback.METRICS),band=enum(*feedback.BANDS),
        severity=enum('critical','major','minor'),remedy=enum('shape','opened','placement','finish','lighting'),
        evidence=TEXT,fix=TEXT),0,15)
ACTION_REVIEW=obj(**ACTIONABLE,fields=field_review.ARCH,replans=replanning.REPLANS,
                 opened=array(obj(module=TEXT,parent=TEXT,judgment=TEXT),0,45),
                 missing=array(obj(module=TEXT,evidence=TEXT,fix=TEXT),0,12))
RENDER_REVIEW=obj(legible=BOOL,lighting=enum('good','dark','bright','uneven'),missing_surfaces=BOOL,
                  structural_failures=array(obj(module=TEXT,evidence=TEXT,fix=TEXT),0,6),
                  intensity_ratio=NUM,summary=TEXT)

def render(job,root,sc,mode):
    maps=bake(sc,root,job.root/'texture_cache')
    job.event('textures.baked',revision=root.name,count=len(maps)*3,sha256=sha(root/'textures.json'))
    if getattr(job,'accelerated',False) and mode!='mesh':
        import sys
        rc,f=job.process('blender_'+mode,[sys.executable,'-m','forma.compute',root,mode],timeout=2200)
    else:
        rc,f=job.process('blender_'+mode,[sys.executable,HERE/'blender.py',root,mode],
                   extra={'OMP_NUM_THREADS':'28','FORMA_THREADS':'28','OPENBLAS_NUM_THREADS':'1'},timeout=2200)
    out=dict(mode=mode,mesh_index=sha(root/'meshes.json'),triangles=sum(m['triangles'] for m in read(root/'meshes.json')))
    if mode!='mesh':
        for p in [root/'reference.png',root/'top.png',*sorted(root.glob('detail_*.png'))]:
            with Image.open(p) as im:
                x=np.asarray(im.convert('RGB'));require(x.size and im.width>=500,'empty render')
                out[p.name]=dict(sha256=sha(p),size=[im.width,im.height],rgb=x.mean(axis=(0,1)).round(2).tolist(),
                    std=round(float(x.std()),2),black=round(float((x.max(2)<5).mean()),5),white=round(float((x.min(2)>251).mean()),5))
    if mode=='final':
        job.process('reopen_blend',[sys.executable,HERE/'check_blend.py',root],timeout=600)
        check=read(root/'blend_check.json')
        require(check['passed'] and check['sha256']==sha(root/'scene.blend'),'blend integrity failure')
    dump(root/'render.json',out)
    job.event('blender.rendered',mode=mode,triangles=out['triangles'],views=len([k for k in out if k.endswith('.png')]))
    return out

def inspect_targets(modules,previous,compact):
    """Prioritize unresolved errors. Otherwise pick one large articulated
    subject to see individual mechanisms from the matched camera."""
    owners={m['id'] for m in modules}
    serious=list(dict.fromkeys(e['module'] for e in (previous or {}).get('findings',[])
                               if e['module'] in owners and e['severity']!='minor'))
    if serious:return serious[:1 if compact else 2]
    if not compact:return []
    priority={}
    for m in modules:
        n=m.get('min_slides',0)+m.get('min_hinges',0)
        free_axes=n-m.get('min_strokes',0)
        if free_axes<2:continue
        x,y,u,v=m['box']
        priority[m['id']]=(u-x)*(v-y)*(free_axes+.35*n)
    return [max(priority,key=priority.get)] if priority else []

def broad_palette(sc):
    """Review the shell and largest finishes per owner. Tiny accents are
    visible in the renders and their local author still has the full source."""
    from collections import defaultdict,Counter
    areas=defaultdict(Counter)
    for b in sc['bodies']:
        for s in b['vis']:
            sizes=sorted(s.get('s',()) or ())
            if len(sizes)>=2:areas[b['module']][s['mat']]+=sizes[-2]*sizes[-1]
    chosen={n for k,t in areas.items() for n,area in t.most_common(None if k=='shell' else 5)}
    return [m for m in sc['palette'] if m['name'] in chosen]

def compare(work,root,sc,final=False,previous=None):
    bounded=getattr(work.job,'accelerated',False)
    focus={}
    mods=[{k:m[k] for k in ('id','title','mode','origin','size','box','yaw_deg')} for m in work.plan['modules']]
    overview=[('SOURCE, sole reference',work.photo,2080),
              ('CANDIDATE Cycles, same framing intended',root/'reference.png',1920),
              ('CANDIDATE top inspection; architecture hidden',root/'top.png',1050)]
    overview.extend(('CANDIDATE supplementary angle',p,770 if bounded else 1100) for p in sorted(root.glob('detail_*.png')))
    targets=inspect_targets(work.plan['modules'],previous,bounded)
    actions_frozen=work.plan.get('actions_frozen',False)
    if actions_frozen:
        from .alignment import select_views
        targets=select_views(work.plan,previous)
    if targets:
        focus=zooms(work,root,sc,targets)
        for k in focus:
            overview.extend(view_pair(root,k))
    for i,reg in enumerate((previous or {}).get('regions',[])[:(0 if bounded and focus else 1)]):
        try:
            a=crop(work.photo,root/'zooms'/('photo%d.png'%i),reg['box'],.065)
            b=crop(root/'reference.png',root/'zooms'/('render%d.png'%i),reg['box'],.065)
            size=710
            overview.extend([('SOURCE detail '+reg['reason'],a,size),('CANDIDATE same region',b,size)])
        except ValueError:pass
    prompt=AXES+"""
You are the independent visual acceptance reviewer. Look at supplied images now. Compare a novel geometric reconstruction with the supplied reference image. Judge the current build strictly using visible evidence. Account for ambiguity from one view. Score layout (identity and position of visible items), viewpoint (lens, scale and perspective), structure (silhouettes, panel/door counts, proportions), details (functionally important parts, textiles, believable highlights and edges), materials (color and finish), lighting on 0..100. 90-100 excellent detailed likeness with small differences, 80-89 strong recognizable reconstruction with some visible differences, 70-79 approximate and visibly improvable, 50-69 notable missing/coarse areas, below 50 fundamental error. Do not mistake a pretty render for a faithful one. Avoid double counting the same issue. Expect differences from a photo in a simulator. State critical or major findings only for important mismatches that materially affect recognition, missing subjects, occlusions or grossly broken geometry. Give localized practical fixes based on visible evidence, not invented measured dimensions. ONLY use module IDs listed, or 'camera' and 'palette' for global issues. Give absolute recommended camera with signs as specified, absolute exposure EV (higher brighter), palette edits for impactful discrepancies only and normalized regions to inspect next. If changing camera ensure it fits inside room free space. Do not force changes to plausible uncertain features. For matched detail crops inspect silhouettes, edges and occlusion in the common frame. Severity must reflect the visual and functional impact in the complete reference. State what is visibly misplaced and how it affects recognition when flagging an important error. Use concise English for text fields.
Room, camera, exposure """+encode([sc['room'],sc['camera'],sc['exposure']])
    if bounded:
        # Keep the full scoring rubric. Send the editable data once, in rows.
        offsets=work.plan.get('placement_fit',{}).get('offsets',{})
        rows=[[m['id'],m['title'],(np.asarray(m['origin'])+np.r_[offsets.get(m['id'],[0.,0.]),0.]).round(5).tolist(),
               m['size'],m['yaw_deg'],m['wall']] for m in work.plan['modules']]
        palette=broad_palette(sc) if actions_frozen else sc['palette']
        colors=[' '.join(str(m[k]) for k in ('name','kind','color','roughness','metallic')) for m in palette]
        prompt+="""
Return short evidence and fix strings, each under 45 English characters. Summarize repeated small issues by owner. Keep every critical and major issue. Mark at most two requested zoom regions. After scoring independently, include a move only for a clear placement error. dx,dy are small world shifts in metres from listed center. yaw_deg is the new absolute product heading as specified. Leave moves empty for structural errors; they need actual program changes.
Owners [id,title,world origin,oriented size,current yaw,wall] """+encode(rows)
        prompt+='\nSurface name kind hex roughness metallic\n'+'\n'.join(colors)
        prompt+='\nPixel diagnostics '+encode(read(root/'render.json')['reference.png'])
    else:
        prompt+='\nOwners '+encode(mods)+'\nPalette '+encode(sc['palette'])+'\nCounts '+encode(summary(sc))+'\nColor diagnostics '+encode(read(root/'render.json'))
    if actions_frozen:
        prompt+="""
Evaluate the visible exterior of every subject and the completeness of the whole picture. Check for omitted or unrecognizable objects, including small articles, cropped areas and the edges of support surfaces. Return each real omission in missing with an assigned owner. Do not repeat it in findings. A present but imperfect part belongs in findings. Judge proportions, relative positions, silhouette, details, texture, material and lighting from the actual renders. Assess the complete 3D build and opened state as well as the exterior. Simplified motion never excuses a missing structural member. Mark discrepancies that materially affect appearance or function as major. Do not let a good mean score hide an omission. Return concise English evidence.
Select the smallest effective remedy per finding. 'placement' is ONLY a rigid move of an entire owner, and needs a corresponding moves entry. 'finish' is ONLY a base color or reflectance change with a matching palette_edits entry. Use 'shape' for profile, missing detail, pattern/texture, attachment, proportions or a relative pose within an owner, 'opened' for internal structure, 'lighting' for light distribution. Do not repeat the same flaw across these categories.
Inventory by owner """+encode([[m['id'],m['loose'],m['installed']] for m in work.plan['modules']])
        links=coordination.trace_placement(sc,work.plan,root)
        dump(root/'blocked.json',links)
        work.job.event('placement.traced',revision=root.name,count=len(links),
                       mesh=sum(bool(t['mesh_at_goal']) for t in links),sha256=sha(root/'blocked.json'))
        prompt+=replanning.GUIDE
        prompt+="""
One measurable defect per finding. target=primary for overall, else exact local body, child or branch ID. metric=single most affected quantity, span_x/y/z in local axes, position for displacement, construction for topology. band=whole unless confined to lower/middle/upper third of that target. Separate different regions and objects. Check floor contact footprints independently of tall silhouettes and nearby items. Never assume a supplied ID proves identity.
"""
        hints=work.feedback.hints() if hasattr(work,'feedback') else []
        if hints:
            prompt+='Reuse these measurement keys only when that same defect is independently visible now. '+encode(hints)
        if links:
            prompt+='\nProposed translations blocked [subject,neighbor,unapplied world XY metres,projection error before/if moved,limitation,body]. Distinguish conservative sweeps from actual geometry. Check both outlines against the photo. The fitter can jointly reposition or remodel the pair. '+encode(coordination.summary(links))
        prompt+=field_review.brief(root,overview,work,sc)
        if work.plan.get('v08'):
            from .relation_review import brief
            prompt+=brief(work,root,sc)
    valid={m['id'] for m in mods}|{'camera','palette'}
    def check(v):
        for s in v['scores'].values():require(0<=s<=100,'scores 0..100')
        for e in v['findings']:require(e['module'] in valid,'unknown module '+e['module'])
        if actions_frozen:
            for field in v['fields'].values():require(0<=field['score']<=100,'field score 0..100')
            for x in v['missing']:require(x['module'] in work.modules,'use assigned owner')
        if v['change_camera']:check_camera(v['camera'],sc['room'])
        require(-5<=v['exposure']<=5,'invalid exposure')
    rev=approved(work.brain,'visual_final' if final else 'visual_critique',prompt,overview,
                 ACTION_REVIEW if actions_frozen else PROGRAM_REVIEW if bounded else REVIEW,check,effort='medium' if bounded and (not final or actions_frozen) else 'high',tokens=10000)
    if actions_frozen:
        rev['blocked']=links
        replanning.bind_findings(work.plan,rev)
    metrics=rev['scores']
    avg=sum(metrics.values())/len(metrics)
    raw=read(root/'render.json')['reference.png']
    strong=raw['white']<.34 and raw['black']<.33 and raw['std']>=13
    rev.update(mean=round(avg,2),pixels_ok=strong,reference_sha256=sha(work.photo),candidate_sha256=sha(root/'reference.png'))
    limits=visual_criteria(actions_frozen)
    rev['passed']=(strong and avg>=limits['average_gte'] and min(metrics.values())>=limits['min_gte']
                   and min(metrics['layout'],metrics['structure'])>=limits['layout_structure_gte']
                   and not any(x['severity'] in ('critical','major') for x in rev['findings']))
    if actions_frozen:
        assess_action_review(rev)
        field_review.assess(rev)
    dump(root/'visual.json',rev)
    work.job.event('vision.review',revision=root.name,final=final,scores=metrics,mean=rev['mean'],passed=rev['passed'],
                   serious=sum(c['severity']!='minor' for c in rev['findings']))
    return rev

def assess_action_review(rev):
    failures=[]
    failures.extend(dict(f,severity='critical') for f in rev['missing'])
    rev['findings']=failures+rev['findings']
    v=rev['scores']
    rev['complete']=not failures
    limits=visual_criteria(True)
    rev['passed']=bool(rev['passed'] and not failures and sum(v.values())>=limits['average_gte']*len(v)
                       and min(v['lighting'],v['materials'])>=limits['materials_lighting_gte'])

def adjust(work,root,sc,review,polish=False):
    import re
    plan=work.plan;changed=False
    if review['change_camera']:
        plan['camera']=review['camera'];changed=True
    if review['change_exposure']:
        plan['exposure']=review['exposure'];changed=True
    for patch in review['palette_edits']:
        for m in plan['palette']:
            if m['name']==patch['material'] and re.fullmatch('#[0-9a-fA-F]{6}',patch['color']) and 0<=patch['roughness']<=1 and 0<=patch['metallic']<=1:
                m.update({k:patch[k] for k in ('color','roughness','metallic')});changed=True
    if not review['pixels_ok'] and not review['change_exposure']:
        level=np.mean(read(root/'render.json')['reference.png']['rgb'])
        plan['exposure']=float(np.clip(plan['exposure']+np.clip(np.log2(125/max(1,level))*1.5,-2,2),-4,4));changed=True
    findings=sorted(review['findings'],key=lambda x:('critical','major','minor').index(x['severity']))
    assigned={};shots=[('Current Cycles reconstruction for comparison',root/'reference.png',1470),('Top view',root/'top.png',850)]
    for f in findings:
        if f['module'] in work.modules:assigned.setdefault(f['module'],[]).append(f)
    limit=2 if polish else 4
    work.focus_rounds=getattr(work,'focus_rounds',{})
    selected=[k for k,issues in list(assigned.items())[:limit] if work.module(k)['mode']!='shell' and any(e['severity']!='minor' for e in issues)]
    measurements=zooms(work,root,sc,selected) if selected else {}
    for k,items in list(assigned.items())[:limit]:
        if not polish and changed and all(v['severity']=='minor' for v in items):continue
        work.focus_rounds[k]=work.focus_rounds.get(k,0)+1
        extra=list(shots);local=''
        if k in measurements:
            extra.extend(view_pair(root,k))
            local=guidance(work,root,k,measurements[k],items,work.focus_rounds[k])
        work.patch(k,'Independent visual inspection. Match photo and retain measured clearances. Only improve the assigned module: '+
                 encode(items)+'\nReviewer summary: '+review['summary']+'\nActual world extents: '+encode(compact_bounds(sc,[k]))[:2800]+
                 '\n'+local,extra)
        changed=True
    if not changed:
        # A broad mismatch can lack a localized repair. Ask for one actionable change.
        choice=work.brain.ask('focus_repair','Select one owner for resolving the visible discrepancy and explain the necessary structural modeling changes. '+
             encode(review)+'\nOwners: '+encode(list(work.modules)),[('Source',work.photo),*shots],obj(module=enum(*work.modules),detail=TEXT),tokens=4000)
        work.patch(choice['module'],choice['detail'],shots)
    work.job.event('vision.rework',revision=root.name,polish=polish,camera=review['change_camera'],exposure=plan['exposure'])

def review_rtx(work,root,sc,folder):
    pics=[('Source photograph',work.photo,1600),('Blender preview',root/'reference.png',1550)]
    for png in sorted(folder.glob('rtx_*.png')):pics.append(('Isaac Sim '+png.stem,png,1320))
    owners=list(work.modules)
    q=work.brain.ask('isaac_review',"""Compare these real Isaac Sim RTX frames to the source and Blender preview of the same build. Check for export failures (missing/black surfaces or fixtures, normals, blown-out or dark lighting, gross geometry, camera clipping). Distinguish expected renderer color differences and glass/roughness shading from actual breakage. Supplementary cameras are for detail inspection only. Do not require re-modeling simply because the rendering engine differs. If a repair is essential report relevant module and specific geometry fault. intensity_ratio is a suggested multiplier on all lights, normally 1.0 when readable. Use concise English. Owner ids: """+encode(owners)+'\nMetrics '+encode(read(folder/'rtx.json')),pics,RENDER_REVIEW,
                 effort='medium' if getattr(work.job,'accelerated',False) else 'high',tokens=6800)
    metrics=read(folder/'rtx.json')
    q['passed']=q['legible'] and not q['missing_surfaces'] and not q['structural_failures'] and all(f['passed'] for f in metrics)
    dump(folder/'visual.json',q)
    work.job.event('isaac.visual',passed=q['passed'],lighting=q['lighting'],broken=len(q['structural_failures']))
    return q
