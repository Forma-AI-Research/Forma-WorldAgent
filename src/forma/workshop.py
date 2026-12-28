"""Image-conditioned code synthesis and repair. The control process cannot exec generated text."""
from .common import BASE,HERE,read,dump,stem,encode,require,atomic,sha,clean
from .assembly import execute,summary,build,by_id,bounds,descriptor
from .contacts import inspect,Boxes
from .surfaces import check_mat,KINDS
from .planning import AXES
from .brain import TEXT,obj,array
from pathlib import Path
from collections import defaultdict
import numpy as np
import re,json,copy,math

def api_text():
    symbols=('body','fixed','frame','hinge','slide','action','material','proxy','box','trim','cyl','ball',
             'ring','rod','beam','tube','mesh','loft','label','roller','area','soft')
    sig=[l[4:].split('):')[0]+')' for l in (HERE/'kit.py').read_text().splitlines() if l.startswith('def ') and l[4:].split('(')[0] in symbols]
    return '\n'.join(sig)
MANUAL=AXES+"""
You design one module. Output a small complete Python program using ONLY the preloaded constructors below. No imports, bpy, numpy, files, classes, dunders, or global. No explanatory markdown. Execute your generators at top level. Available: int float str bool zip enumerate range max min len list tuple dict sorted set sum abs reversed round next pow all any map filter isinstance Exception ValueError; math random sin cos pi tau sqrt radians add(a,b) sub(a,b) mul(vector,scalar) dot unit. W,D,H are room dimensions. O in signature denotes (0,0,0); in code write (0,0,0). All rotations are DEGREES (rx,ry,rz) applied X then Y then Z, or one number for Z yaw, positive right hand rule. Only rotations use degrees, math.sin etc use radians.
""" + api_text()+"""
Contract:
* All lengths in meters. Root coordinates relative to this module's given origin/yaw. Do NOT add module origin or yaw again. frame(parent,p,rot) is a local subframe in that same body. Every part center c is in the specified frame. s is full (width,depth,height). Use short unique English IDs starting A-Z/a-z <35 chars. Body id becomes MODULE_name. Geometry returns the input frame. Body, fixed, frame, slide and hinge return Frame handles, not strings. No access to internal state. No need to return anything.
* body(name,xyz,mass,yaw,friction=.70,com=None,support='auto') for each independent free body. Use physically plausible mass kg, low centered ballast com in BODY frame for heavy freestanding cases with opening fronts, ensure their footprint holds during opening. com defaults to collision shape centroid. support='floor' for floor roots. For supported props pass the actual supporting body frame as support and position the base within 15mm of its top (world space calculated from relative module positions, auto seated to 0.42mm). Body xyz IS IN MODULE coordinates even with support. Don't stack props on moving doors. Use fixed only for bolted installations. No free floating props. Close wheel support plane at Z=0. One connected rigid body can have many visual & contact parts.
* hinge/slide parent dynamic OR fixed, child name unique; pivot and axis expressed in parent frame. Child origin at pivot; give all child geometry relative to pivot. Limits include closed position 0; hinges degrees, slides meters. Local -Y is default cabinet front. A left hinge whose panel extends to +X swings toward -Y using (-95,0); right hinges use (0,95). Place pivot on EXTERIOR front edge and leave 3-6 mm side gaps and clearance to case. Horizontal hinges need gravity counterbalance (e.g. com on pivot axis), use vertical hinges where appropriate. Default hold=True means full independently operable travel will be tested both directions by external forces with parent tilt <1 degree. Passive wheels, swivels, articulated machine joints/arms/gripper axes only: set hold=False (response test); balance against gravity via COM, link placement and springs. Drive parameters in N,m,s,radians. action(child,mode='stroke',requires=[other_door_frame]) if another part must open fully first. Default action response for hold=False. No weakening travel.
* Account for the mass of EVERY child carried by a joint. Sum gravitational torques in the parent frame, balance a folded linkage using physically plausible integral motors or counterweights and mass centers inside its parts. Retain low resistance to external loads. Never solve drift by extreme stiffness. Loaded lifts should rest on a lower mechanical stop when appropriate. Clearly model the actual supporting feet beneath an overhanging structure. Keep small visual tabs, labels and cables within contact coverage near sliding or lifted parts.
* Independently author every part from the primitives. Make true clear openings, sides, interiors and hinges. Use roller(wheel,width,radius) for a cylindrical collision envelope of a freely rotating axle along X, plus visual cylinder col=False.
* box sizes and proxy sizes are full. box defaults col=True and has bevel r. trim is visual-only box. grain='x','y','z' controls wood grain. Cyl local axis Z centered (rotate (90,0,0) for depth), col=True makes containing oriented BOX. ball radius or 3 radii. rod joins points with cylinder, beam joins points with rectangular section. ring major r, tube radius t. tube has points, no collider. loft levels=[(x,y,z,radiusX,radiusY),...] ascending Z. mesh uses explicit CCW faces (triangles or convex polygons). label defaults facing local -Y; only ASCII legible markings when actually useful. soft is a tailored superellipsoid with welt and tension folds, style pillow/seat/pad/mattress/back, takes full size and seam material, no external image maps. No curving text or cables through other bodies.
* All parts in ONE body may intersect for joinery. Across distinct bodies neither collision OBBs NOR actual visible meshes may ever intersect, including connected neighbors during full motion. Put 1.5-5 mm real gaps incl handles, trim, chair backs, lips, floors and countertop; no exactly touching faces. Each mobile body needs usable collision and picking shape(s). Add proxy(b,c,s,rot) for visual-only parts or compound shapes. No huge fake solid cube around air. Never eliminate a moving part or freeze it to clear conflict. Explicit planar supporting pads fully enclosed by proxy and visually grounded.
* Use palette names as plain strings, or '#RRGGBB' as paint. To add a specialized material use material() with a unique module-prefixed name and kind in """+','.join(KINDS)+""". Physical map scale .008..20 m. Construct original geometry at product-detail quality, with edge rounding, panel joints, convincing thickness, manufactured structure, profiles, fasteners, softened textile folds, internal color variation and restrained evidence-based small details. No generic blocks representing complex objects. Keep coherent. Reuse procedural functions/loops. Avoid tiny hidden detail.
* Only shell installs general illumination. area is a rectangular area light, c/target in module coordinates, power total watts, size scalar or pair, color normalized RGB. For indirect daylight combine large emission openings (off-white or pale blue) with broad lights just INSIDE, allow bounce. For typical rooms start around 10-22 W per square meter in total surface-light power at exposure ~0; avoid clipped bright walls. Floor required, use a solid collider from z<0 to EXACTLY z=0. Walls outside the room. For clearly indoor scenes complete all four walls, including behind the camera, and the ceiling in matching finishes. Retain actual architectural openings. Keep trim and baseboard projections small and declare clearances.
"""
PATCH=obj(reason=TEXT,edits=array(obj(find=TEXT,replace=TEXT),1,32))
def source(text):
    q=text.strip()
    if q.startswith('~~~') or q.startswith(chr(96)*3):q='\n'.join(q.splitlines()[1:-1])
    require(len(q)<105000 and q,'invalid program length')
    return q.strip()+'\n'
def apply(code,p):
    for e in p['edits']:
        a=e['find'];b=e['replace']
        require(bool(a) and code.count(a)==1,'patch needs a unique literal match: '+a[:120])
        code=code.replace(a,b,1)
    return source(code)
def enforce(plan,m,data,*,check_inventory=True):
    s=summary(dict(bodies=data['bodies'],palette=[]))
    names={n['name'] for n in plan['palette']}
    for v in data['materials']:
        check_mat(v)
        require(v['name'] not in names,'cannot redefine scene palette name '+v['name'])
        names.add(v['name'])
    strokes=0;ids=by_id(data)
    for b in data['bodies']:
        if b['mass']>0:require(b['mass']>=.001,'mass below 1g')
        if b['joint']:
            j=b['joint'];lo,hi=j['low'],j['high'];kind=j['type']
            require(j.get('test') in ('stroke','response'),'invalid interaction class')
            if j['test']=='stroke':
                strokes+=1
                require(hi-lo>=(8 if kind=='hinge' else .001),'insufficient real travel '+b['id'])
                require(not(kind=='hinge' and max(abs(lo),abs(hi))>=179),'stroke should be finite (<179 degrees)')
            for k in j['requires']:
                require(k in ids and k!=b['id'] and ids[k]['joint'] and ids[k]['joint']['test']=='stroke','unknown or invalid prerequisite '+k)
        for v in b['vis']:
            for n in (v['mat'],v.get('seam',v['mat'])):require(n in names,'undefined material '+n)
    # Fit loose, filled textile parts before local clearance, without replacing
    # a case, its interior, an attached branch or working access mechanism.
    if m.get('open_program'):
        from .contact_fit import fit
        palette={q['name']:q for q in [*plan['palette'],*data['materials']]}
        owners={x['root'] for x in data['bodies'] if x.get('joint')}
        for body in data['bodies']:
            if body['id'] not in owners:fit(body,palette)
        s=summary(dict(bodies=data['bodies'],palette=[]))
    if check_inventory and m.get('open_program'):
        from .drafting import validate_inventory
        validate_inventory(m,data)
    nums=dict(free=s['free'],hinges=s['hinges'],slides=s['slides'],strokes=strokes)
    missing={k:(n,m['min_'+k]) for k,n in nums.items() if n<m['min_'+k]}
    if check_inventory:require(not missing,'Contract actual,required = '+encode(missing)+'; model the missing mechanisms and independent parts.')
    if m['mode']=='shell':
        require(data['lights'] and sum(v['power'] for v in data['lights'])>0,'add lighting to shell')
        W,D,H=plan['room']
        from .assembly import ext
        floor=False
        for b in data['bodies']:
            if b['mass']:continue
            for q in b['shapes']:
                a,z=ext(b,q)
                if abs(z[2])<.00001 and (z-a)[0]>=W*.97 and (z-a)[1]>=D*.97:floor=True
        require(floor,'one static floor collider covering room up to z=0 is required')
    return nums

def compact_bounds(sc,mods=None,limit=75):
    table={}
    for k,v in descriptor(sc['bodies']).items():
        if mods and not any(k.startswith(t+'_') for t in mods):continue
        table[k]=[v['min'],v['max']]+([v['joint']] if 'joint' in v else [])
        if len(table)>=limit:break
    return table

def ordinary(sc,report):
    items=by_id(sc);issues=list(report['initial'])+list(report['travel'])
    for x in issues:
        for side in ['a','b']:
            b=items[x[side]]
            x['module_'+side]=b['module']
            i=x.get('i' if side=='a' else 'j')
            if i is not None:
                box=b['shapes'][i];x['proxy_'+side]=[np.round(box['c'],5).tolist(),np.round(box['s'],5).tolist()]
    return issues
def promote(sc,plan):
    if plan.get('actions_frozen',False):sc['actions_frozen']=True
    sc['hide_top']=[m['id'] for m in plan['modules'] if m['mode']=='shell']
    sc['aspect']=plan['aspect'];sc['views']=plan['views'];sc['rtx_factor']=plan.get('rtx_factor',118.)
    return sc
def arrange(plan,modules):
    """Resolve small inter-assembly conflicts. Keep load stacks, internal
    kinematics, real travel, and installed fixtures intact. Log all offsets."""
    if plan.get('method')=='object_programs_v1':
        from .clearance import assemble
        return assemble(plan,modules)
    offsets={};steps=[]
    def evaluate():
        return promote(build(plan,modules,shifts=offsets),plan)
    sc=evaluate()
    fixed=by_id(sc)
    stacks={b['id']:b['root'] for b in sc['bodies']}
    for r in sc['placement_log']:
        if r['support']!='floor':stacks[r['body']]=r['support']
    for b in sc['bodies']:
        if b['support'] in fixed:stacks[b['id']]=b['support']
    def base(k):
        for _ in range(len(stacks)):
            if stacks[k]==k:break
            k=stacks[k]
        return k
    all_roots={b['root'] for b in sc['bodies']}
    def weight(report):
        return 100*len(report['initial'])+len(report['travel'])+sum(min(1,x.get('depth_m',0)*5) for x in report['initial']+report['travel'])
    # First separate solids, then protect swept volumes.
    for sweep in [0,15]:
        seen=set()
        for itr in range(13):
            r=inspect(sc,None,sweep)
            issues=r['initial'] or r['travel']
            if not issues:break
            signature=tuple(tuple(v) for k,v in sorted(offsets.items()))
            if signature in seen:break
            seen.add(signature)
            before=weight(r);best=None
            for x in sorted(issues,key=lambda a:-a['depth_m'])[:15]:
                u,v=base(x['a']),base(x['b'])
                if u==v:continue
                axis=np.array(x['direction_move_b']);axis[2]=0.
                d=np.linalg.norm(axis)
                if d<.80:continue
                delta=axis*(x['depth_m']+.0038)/(d*d)
                choices=[]
                for key,sign in [(v,1.),(u,-1.)]:
                    if fixed[key]['mass']<=0:continue
                    change=delta*sign
                    prior=np.array(offsets.get(key,[0.,0.,0.]))
                    if np.linalg.norm(prior+change)>.085:continue
                    choices.append((fixed[key]['mass'],key,change))
                for mass,key,change in sorted(choices):
                    updated={**offsets}
                    for root in all_roots:
                        if base(root)==key:updated[root]=np.round(np.array(offsets.get(root,[0.,0.,0.]))+change,7).tolist()
                    old=offsets;offsets=updated
                    candidate=evaluate();offsets=old
                    t=inspect(candidate,None,sweep)
                    score=weight(t)
                    cost=score+float(np.linalg.norm(change))*.04+mass*.000001
                    if score<before-.0001 and (best is None or cost<best[0]):best=(cost,updated,candidate,key,change.tolist(),x)
                if best is not None:break
            if not best:break
            cost,offsets,sc,key,delta,reason=best
            steps.append(dict(key=key,delta=delta,reason=reason))
    sc['auto_offsets']=offsets;sc['separation_log']=steps
    from .stability import apply as apply_spring_neutrals
    return apply_spring_neutrals(plan,sc)

class Workshop:
    def __init__(self,brain,photo,survey,plan):
        self.job=brain.job;self.brain=brain;self.photo=photo;self.survey=survey;self.plan=plan
        self.modules={};self.codes={};self.versions=defaultdict(int);self.serial=defaultdict(int);self.history=defaultdict(list)
        self.deps=defaultdict(list);self.base=self.job.root/'programs'
    def module(self,k):return next(q for q in self.plan['modules'] if q['id']==k)
    def context(self,m):
        plan=self.plan
        siblings=[{n:v[n] for n in ('id','mode','title','origin','size','yaw_deg')} for v in plan['modules'] if v['id']!=m['id']]
        evidence=[o for o in self.survey['observations'] if o['id'] in m['objects']]
        nearby={}
        for k,d in self.modules.items():
            if k==m['id']:continue
            for b in d['bodies']:
                if b['joint']:continue
                pair=bounds([v for v in d['bodies'] if v['root']==b['id']])
                if pair:nearby[b['id']]=np.round(pair,4).tolist()
        return (MANUAL+'\nROOM '+encode(plan['room'])+' CAMERA '+encode(plan['camera'])+' LIGHT '+self.survey['lighting']+
             '\nTASK MODULE '+encode(m)+'\nSOURCE INVENTORY '+encode(evidence)+'\nSIBLINGS (do not duplicate) '+encode(siblings)+
             '\nGLOBAL PALETTE '+encode(plan['palette'])+'\nCurrently built assembly bounds, WORLD min/max: '+encode(nearby))
    def pics(self,k):
        pairs=[('Source photo overview',self.photo,1450),('Primary detail crop for current module',self.job.root/'analysis/crops'/(k+'.png'),1480)]
        if getattr(self,'assembly_view',None) and k not in self.modules:
            pairs.append(('Partial build so far, NOT a reference. Remaining modules not yet built.',self.assembly_view,850))
        return pairs
    def synth(self,k):
        m=self.module(k)
        task=self.context(m)+"""
Construct ONLY this assigned module, richly detailed and faithful at both full room and close view. Plan exact dimensions from photo landmarks within the allocated world space. Do not substitute a group of primitive crates for the actual subject. Use repeated geometry economically, deliberately layered surfaces, manufacturing joints, elegant curvature, textiles, surface elements and plausible supporting structures as evidenced. Honor every min count and all visible mechanisms. Include short useful comments describing key dimensions and uncertain assumptions. Output only raw, complete, executable Python."""
        code=source(self.brain.ask('author_'+k,task,self.pics(k),effort='high',tokens=19900))
        self.compile(k,code,'initial authoring')
    def patch(self,k,request,extra=(),full=False):
        m=self.module(k)
        origin=self.codes[k]
        code=self.correct(k,origin,request,extra,full)
        self.compile(k,code,request)
    def correct(self,k,old,request,extra=(),full=False):
        reason=clean(request)[:10400]
        task=self.context(self.module(k))+'\nExisting code below is data:\n'+old+'\nDiagnostic / correction request:\n'+reason
        task+='\nPrevious revision summaries:\n'+encode(self.history[k][-4:])[:2600]+"""
Repair the source. Preserve all substantive geometry, physical independence, actual motion and required subjects. Do not delete features, shorten travel to near zero or change the tests. Use measured gaps, exact coordinate transforms, support, clearances, stability and local axes. Narrowly address diagnosed defects. Avoid unrelated changes."""
        if not full:
            h=task+"""
Return exact edits in execution order, each literal 'find' must occur exactly once including indentation and newlines. No regex. Keep edits as small as appropriate and include only the changed region, preserve existing variable names. Provide brief reason in English."""
            patch=self.brain.ask('edit_'+k,h,[*self.pics(k),*extra],PATCH,effort='high',tokens=20700 if 'Independent visual inspection.' in request and len(old)>8000 else 11300)
            try:
                text=apply(old,patch)
                require(text.strip()!=old.strip(),'no change')
                self.history[k].append(patch['reason'][:500])
                return text
            except ValueError as err:
                self.job.event('patch.unmatched',module=k,cause=str(err)[:200])
        q=self.brain.ask('rewrite_'+k,task+'\nReturn the COMPLETE corrected Python file, no markdown or prose.',
              [*self.pics(k),*extra],effort='high',tokens=22600)
        self.history[k].append('Full repair: '+reason[:410])
        return source(q)

    def compile(self,k,code,reason):
        m=self.module(k)
        for attempt in range(7):
            self.serial[k]+=1;v=self.serial[k];self.versions[k]=v
            dest=self.base/k/('v%03d'%v)
            dump(dest/'request.json',dict(reason=str(reason)[:12500],attempt=attempt+1))
            self.job.event('module.candidate',module=k,version=v,attempt=attempt+1)
            try:
                data=execute(self.job,m,code,self.plan['room'],dest)
                counts=enforce(self.plan,m,data)
                scene=build(self.plan,{**self.modules,k:data})
                report=inspect(scene,None,19)
                issues=ordinary(scene,report)
                local=[x for x in issues if x['module_a']==x['module_b']==k]
                dump(dest/'preflight.json',dict(counts=counts,same_module=local,external=len(issues)-len(local)))
                # Local checks catch self-intersections in mechanisms before global layout.
                # Leave inter-assembly shifts and compound contacts for the scene solver.
                self_hit=[x for x in local if by_id(scene)[x['a']]['root']==by_id(scene)[x['b']]['root']]
                if self_hit and attempt<2:
                    raise ValueError('Self collision(s). OBB centers/sizes in body local, direction_move_b in WORLD. '+
                                     encode(self_hit[:14])+'\nworld bounds '+encode(compact_bounds(scene,[k]))[:3400])
                break
            except (ValueError,KeyError,TypeError,IndexError,ArithmeticError) as ex:
                msg=clean(str(ex))[:9700]
                dump(dest/'rejected.json',dict(diagnostic=msg))
                self.job.event('module.rework',module=k,version=v,problem=msg[:300])
                if attempt==6:raise
                code=self.correct(k,code,msg,full=attempt in (2,5))
        self.codes[k]=code;self.modules[k]=data
        self.job.event('module.accepted',module=k,version=v,sha256=sha(dest/'input/build.py'),counts=counts,local_open=len(local))
    def scene(self,dest):
        dest.mkdir(parents=True,exist_ok=True)
        sc=arrange(self.plan,self.modules)
        from .object_types import sync_modeling_types
        sync_modeling_types(self.plan,sc)
        for k,code in self.codes.items():atomic(dest/'source'/(k+'.py'),code)
        dump(dest/'plan.json',self.plan);dump(dest/'versions.json',dict(self.versions))
        dump(dest/'scene.json',sc)
        self.job.event('assembly.built',revision=dest.name,counts=summary(sc),seated=len(sc['placement_log']),
                       offsets=sc['auto_offsets'],sha256=sha(dest/'scene.json'))
        return sc
    def address(self,sc,issues,images=(),limit=5):
        """Assign measurable conflicts to their owning programs. Recompile each edit."""
        queue=defaultdict(list);items=by_id(sc)
        for issue in issues:
            if 'module' in issue:owner=issue['module']
            elif 'id' in issue:owner=items[issue['id']]['module']
            else:
                a,b=items[issue['a']],items[issue['b']]
                if issue.get('joint'):
                    c=items[issue['joint']];other=a if c['module']!=a['module'] else b
                    if other['mass'] and other['root']!=c['root'] and other['joint'] is None and other['mass']<12:
                        owner=other['module']
                    else:owner=c['module']
                elif not a['mass']:owner=b['module']
                elif not b['mass']:owner=a['module']
                else:owner=min((a,b),key=lambda v:items[v['root']]['mass'])['module']
                if a['module']!=b['module']:
                    signature=tuple(sorted((issue['a'],issue['b'])))+(issue['kind'],)
                    hist=self.deps[signature]
                    if len(hist)>=2 and hist[-1]==hist[-2]==owner:
                        alt=b if a['module']==owner else a
                        if self.module(alt['module'])['mode']!='shell':owner=alt['module']
                    hist.append(owner)
            queue[owner].append(issue)
        for k,entries in sorted(queue.items(),key=lambda x:-len(x[1]))[:limit]:
            nearby={k}
            for x in entries:
                nearby.update(items[x[t]]['module'] for t in ['a','b','id'] if t in x and x[t] in items)
            task="""Fix these measured issues in this module. Other programs are immutable to you.
Numbers in meters unless explicitly mm or degrees. For OBB, i,j index each body's proxy list, proxy_a and proxy_b are [center,size] LOCAL to each body. direction_move_b is the WORLD direction for B to clear A; multiply by depth_m plus ~3 mm. For MESH point is a WORLD face intersection. 'first' and 'last' are sampled joint coordinates, a swept collision must clear at ALL positions. Preserve real access (normally 85-110 degree doors and 65-85% drawer extraction), use realistic limit changes only if physically justified. A misaligned module may change its LOCAL body positions or dimensions slightly. Check supports, couplings, hidden hinges, handles, small trim, offsets and programmed vertical seating. For stability issues correct the true cause, e.g. a collision or unstable mass distribution, don't pin things. If coupled props move along with parent body also update independent props above in module coordinates. Solve all repeated issues of same cause.
Issues: """+encode(entries[:24])[:6450]+'\nWorld AABB and joint [kind,parent,limits] summary: '+encode(compact_bounds(sc,nearby))[:3400]+'\nAuto translations of entire stacks (recomputed after changes): '+encode(sc.get('auto_offsets',{}))[:850]
            self.job.event('rework.assigned',module=k,issues=len(entries),category=entries[0]['kind'])
            self.patch(k,task,images)
