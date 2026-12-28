"""Explicit grasp and action identities. There are no object constructors here."""
import re
from .brain import TEXT,obj,enum,array,vec
from .common import require,dump,encode,sha
from .planning import crop
from .object_types import ObjectType, RECOGNITION
from .fitting import box_clip

ACTION_RULES="""Interaction policy. Prioritize silhouette, details, finishes, light and ALL independent items, especially the foreground and small props on work surfaces. Each separately liftable item is a separate loose root, including each pillow, appliance, controller and document. Articulate ONLY meaningful access doors (including hinged appliance fronts), sliding leaves, drawers and internal pullouts where consistent with the object's function and available space, and one yaw per swivel seat. Count each once. All except yaw are strokes. Wheels, forks, buttons, casters, lift/tilt controls, grippers, equipment linkages, hoses etc must still be modeled in their photographed pose as detailed geometry belonging to their carrier. No extra degrees of freedom or detached parts. Inspect closed handles, framed windows, gaps, latches and hinges on supported devices. Include their functional access fronts, not just the host support. Decide what each opened object would reveal from ordinary use, its approximate size and construction. Infer unseen features cautiously. Never assume every opening is for storage. Model complete structural branches, including the partly hidden far side. Keep glass panel, handle and hinges with their door, casters with base, arms and back with seat. Do not invent mechanisms for plain furniture. Distinct short ASCII identifiers [A-Za-z][A-Za-z0-9]* up to 12 characters."""
MOTION="""hinge(parent,name,pivot,axis='Z',limits=(0,100),mass=1,*,damping=.85,stiffness=0,hold=True,yaw=0,com=None) and slide(parent,name,pivot,axis='Y',limits=(-.3,0),mass=1.6,*,damping=18,stiffness=0,hold=True,yaw=0,com=None) return child frames. Use exact child name from actions. Parent is listed root frame. Pivot + axis are in parent frame. Child geometry is RELATIVE TO PIVOT. Closed at 0. 'door' uses the inferred hinge axis, e.g. on an ordinary side-hinged front use vertical hinge, left pivot on OUTSIDE front corner limits=(-93,0) or right (0,93), keep rear of panel 5mm from casing and neighboring doors clear throughout. 'drawer', 'bin', 'sliding' use slide; hand-operated hold=True. For each opening, use its purpose and physical construction to infer what moves, what stays behind and any working volume. Real supports and obstructions belong in both visible and collision geometry. When a device accepts objects, its opening must lead to usable space appropriate to the device. A service cover might reveal a mechanism with no usable capacity. Keep plausible travel and leave clearance through the full motion. For EACH 'bin' call action(child,requires=[doorFrame]) with corresponding already constructed door frame(s); parent the bin on carcass, not door. Prefer flush door interiors to prevent blocking the swing. Use realistic masses, stable parent and modest bearing damping. 'swivel' only: hinge on Z, limits=(-360,360),hold=False,stiffness=0,damping=.08. Entire upholstered chair upper rotates as one, column aligned to axis, sturdy base with attached detailed static casters with broad stable floor contact. No roller() bodies."""
KINDS={'door':'hinge','drawer':'slide','bin':'slide','sliding':'slide','swivel':'hinge'}
PIECE=obj(module=TEXT,parent=TEXT,name=TEXT,basis=enum('observed','occluded','inferred'),description=TEXT)
DETAILS=obj(
    structures=array(PIECE,0,22),
    interiors=array(obj(module=TEXT,parent=TEXT,children=array(TEXT,1,35),purpose=TEXT,
            accepts=enum('yes','no','uncertain'),construction=TEXT,space=TEXT,basis=TEXT),0,45),
    additions=array(obj(module=TEXT,name=TEXT,box=vec(4),description=TEXT,physical_type=enum(*ObjectType)),0,12),
    actions=array(obj(module=TEXT,parent=TEXT,child=TEXT,role=enum(*KINDS),requires=array(TEXT,0,4)),0,90),
    assumptions=array(TEXT,0,5))

def inventory(original,job):
    return original.split('Give ALL identifiable')[0]+ACTION_RULES+'\nAdditional context '+encode(job.priorities)

def ident(n):
    require(re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,23}',n),'use short local names, got '+n)

def resolve(plan,priorities,res):
    """Called on a private copy until the plan is consistent."""
    owners={m['id']:m for m in plan['modules'][1:]}
    for m in plan['modules']:
        m.update(actions=[],structures=[],interiors=[],details=dict(m.get('details',{})))
    def names(m):return m['loose']+m['installed']
    for row in res['additions']:
        m=owners[row['module']];name=row['name'];ident(name)
        if name not in names(m):
            m['loose'].append(name)
            m['min_free']=len(m['loose'])
            if m['installed']:m['mode']='mixed'
        require(name in m['loose'],'use loose root for '+name)
        if 'physical_type' in row:
            m.setdefault('physical_types',{}).setdefault(name,row['physical_type'])
        m['details'][name]=box_clip(row['box'])
        m['evidence']+=' '+name+' '+row['description']
    for a in res['actions']:
        m=owners[a['module']];ident(a['child'])
        require(a['parent'] in names(m),'invalid parent '+encode(a))
        require(a['child'] not in names(m),'child conflicts with root '+encode(a))
        require((a['role']=='bin')==bool(a['requires']),'only internal bin needs one or more door prerequisites '+encode(a))
        m['actions'].append(dict(a,type=KINDS[a['role']],test='response' if a['role']=='swivel' else 'stroke'))
    for p in res.get('structures',[]):
        m=owners[p['module']];ident(p['name'])
        require(p['parent'] in names(m),'part parent must be a root '+encode(p))
        require(p['name'] not in [q['name'] for q in m['structures']],'duplicate rigid part '+encode(p))
        m['structures'].append(p)
    for p in res.get('interiors',[]):
        m=owners[p['module']]
        ids={a['child'] for a in m['actions'] if a['parent']==p['parent'] and a['role']!='swivel'}
        # A note that a pure rotation exposes no interior is useful evidence,
        # but is not an access pose. Never drop a real or unknown opening.
        turns={a['child'] for a in m['actions'] if a['parent']==p['parent'] and a['role']=='swivel'}
        if p.get('accepts')=='no' and p['children'] and set(p['children'])<=turns:
            continue
        require(set(p['children'])<=ids,'use the actual opening names on the same parent '+encode(p))
        require(not ids.intersection(c for prior in m['interiors'] for c in prior['children']).intersection(p['children']),'describe each opening only once')
        m['interiors'].append(p)
    for k,m in owners.items():
        if 'interiors' in res and not res.get('partial'):
            described={c for p in m['interiors'] for c in p['children']}
            absent={a['child'] for a in m['actions'] if a['role']!='swivel'}-described
            require(not absent,'describe plausible opened appearance and use for '+k+' '+str(sorted(absent)))
        rows=m['actions'];by={a['child']:a for a in rows}
        require(len(by)==len(rows),'duplicate action '+k)
        for a in rows:
            for dep in a['requires']:
                door=by.get(dep,{})
                require(door.get('role')=='door' and door['parent']==a['parent'],'bin requires matching door '+encode(a))
        axes=[a['parent'] for a in rows if a['role']=='swivel']
        require(len(axes)==len(set(axes)) and set(axes)<=set(m['loose']),'one swivel per loose base '+k)
        require(rows or not (m['min_hinges']+m['min_slides']),'missing required actions for '+k)
        m.update(min_hinges=sum(a['type']=='hinge' for a in rows),
                 min_slides=sum(a['type']=='slide' for a in rows),min_strokes=len(rows)-len(axes))
    plan['actions_frozen']=True
    plan['priorities']=priorities
    plan['approximations'].extend(res['assumptions'])
    return plan

def freeze(brain,photo,plan,survey,path):
    job=brain.job
    pics=[('Uncropped source for ALL 0..1000 coordinates',photo,2260)]
    context=[]
    for m in plan['modules'][1:]:
        context.append({k:m[k] for k in ('id','title','loose','installed','motion','box','details','size','evidence','shape_study') if k in m})
        rect=m['box']
        # Include the support and its upper surface even if it has no assigned props.
        height=rect[3]-rect[1]
        region=box_clip([rect[0]-18,rect[1]-max(50,.24*height),rect[2]+18,rect[3]+16])
        shot=crop(photo,path/'evidence'/(m['id']+'.png'),region,0.)
        pics.append((m['id']+' context, region on full image '+encode(region),shot,620))
    from .source_details import prepare
    pics.extend(prepare(photo,plan['modules'][1:],path/'closeups',inventory=True))
    prompt=ACTION_RULES+'\nFor additions only: '+RECOGNITION+"""
Second independent coverage check. Inspect crops of worktops and foreground for omissions. additions ONLY for missing loose items or a correction to an existing prop (reuse exact name in that case). Do not duplicate synonyms. A provisional identifier is a location label. Recheck the actual object on the original close-ups. If an early guess is misleading, correct the description explicitly and reuse the existing key in additions. Distinguish any visible controls and functional surface details from reflections and from adjacent objects. Use absolute [left,top,right,bottom] in 0..1000 over WHOLE original image, y downward. List final actions for ALL modules, e.g. every separate cabinet front. Each parent an exact local root listed in that module. Unique short local child names. role door=hinged access, sliding=sliding leaf, drawer=external drawer, bin=internal pullout behind hinged doors (requires list of corresponding door CHILD names on same carcass); swivel=seat yaw. Otherwise requires=[]. Measure full-photo coordinates by converting from the crop bounds. Describe distinctive details, orientation and placement in 60 English characters. Record inferred hidden features in assumptions.
Interiors: reason from ordinary use, observations, construction, estimated exterior dimensions and space needed for mechanisms. For every operating leaf and pullout, identify likely purpose, what should be seen when opened, whether objects normally go inside (yes/no/uncertain), and what space remains. Estimate credible usable size as approximate ranges ONLY if justified, allowing for walls, equipment, tracks, cavities and access. Some covers reveal occupied assemblies, others open onto a passage. Never prescribe storage, a particular shape, compartment layout or capacity universally. Separate observation from inference and record uncertainty in basis. Before finalizing the actions, mentally open each compartment and consider independent items or mechanisms INSIDE. Deep low sections, movable containers, runners, recessed pulls or a need for front access can favor internal pullouts. Use ordinary product construction and likely user interaction to choose fixed shelves vs sliding bins for each section. If a pullout normally travels separately include it as an actual bin action on the case, requiring the correct outer leaf. Do not omit an expected interior action just because a front hides it. Do not add motion to fixed trays or shelves. Group like openings on the same parent in children using exact action names. Exclude swivel-only motion from interiors entirely. Use short English fields, <=36 characters each.
Structures: inspect every complex branching object from its mounting points to every distal end. Count branches independently of the number of DOFs. Follow outlines in front of and BEHIND the central support. Examine doubled sockets, separate endpoints, occluded attachments and foreshortening. For sparse machinery, articulated tools, forked mechanisms and comparable irregular structures, record EACH whole attached branch as one named rigid subassembly. A folded near branch does not replace its far counterpart. Check likely bilateral layouts using partial silhouettes and normal construction. Reconstruct a structurally necessary unseen continuation with rationale, avoid inventing unsupported duplicates on asymmetric designs. Do not enumerate ordinary legs, details, moving access leaves or seat mechanisms. Parent is the exact root name. Each short description states mounting side, segment sequence, bends, distal form and evidence or uncertainty. Use [] if no such features.
Check cropped and partly visible subjects such as narrow fronts by reasoning from room context. Account for the usable side of furniture facing away from the lens. Identify separate resting objects vs fixed hardware: soft supports that lift off, small utensils or articles, freestanding modules even if aligned at a wall. A surface pattern, attached trim, or hardware inserted in a fitting is not a new loose object. Re-check for two distinct ends on each multi-branch subject. Avoid speculative siblings if unsupported. Give at most four short assumptions, no repetition.
Priorities """+encode(job.priorities)+'\nGroups '+encode(context)
    from .replanning import blind_read,seed
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        reading=pool.submit(blind_read,brain,photo,path/'closeups')
        combined,reply=_inventory(brain,plan,prompt,pics)
        seed(combined['modules'],reading.result())
    plan.update(combined)
    for m in plan['modules'][1:]:
        row=next(o for o in survey['observations'] if o['id']==m['id'])
        row.update({k:m[k] for k in ('loose','min_free','min_hinges','min_slides','min_strokes','evidence')})
    doc=dict(priorities=job.priorities,inspection=reply,
             groups=[{k:m[k] for k in ('id','loose','installed','actions','structures','interiors')} for m in plan['modules']])
    dump(path/'interaction_contract.json',doc)
    job.event('interaction.frozen',sha256=sha(path/'interaction_contract.json'),actions=len(reply['actions']),
              additions=len(reply['additions']))

def _inventory(brain,plan,prompt,pics):
    from copy import deepcopy
    job=brain.job
    attempts=getattr(job,'limits',{}).get('inventory',2)
    proposals=[]
    for attempt in range(attempts):
        reply=brain.ask('inventory_detail',prompt,pics,DETAILS,effort='medium',tokens=8050)
        try:
            combined=resolve(deepcopy(plan),job.priorities,reply)
            break
        except (KeyError,ValueError,TypeError) as ex:
            proposals.append(reply)
            job.event('plan.rejected',section='inventory_detail',cause=str(ex)[:300])
            prompt+='\nCorrect and return entire response. '+str(ex)+'\nPrevious '+encode(reply)
    else:
        # Keep consistent owner records. An invalid link on one item must not
        # discard valid motion or prop declarations on the other items.
        def salvage(proposal):
            candidate=deepcopy(plan)
            candidates={m['id']:m for m in candidate['modules'][1:]}
            for m in candidates.values():m.update(min_hinges=0,min_slides=0,min_strokes=0)
            clean=dict(actions=[],additions=[],structures=[],interiors=[],partial=True,assumptions=proposal['assumptions'])
            for field in ('additions','actions','structures','interiors'):
                for row in sorted(proposal[field],key=lambda q:q.get('role')=='bin'):
                    trial=dict(clean,**{field:clean[field]+[row]})
                    try:resolve(deepcopy(candidate),job.priorities,trial)
                    except (KeyError,ValueError,TypeError):continue
                    clean=trial
            resolved=resolve(candidate,job.priorities,clean)
            score=(sum(bool(m.get('actions')) for m in candidate['modules']),len(clean['actions']),len(clean['additions']),len(clean['structures']))
            return score,clean,resolved
        _,reply,combined=max(map(salvage,proposals),key=lambda row:row[0])
        combined['inventory_warning']='Inventory review reached its limit. Check the retained items and actions for omissions.'
        combined['approximations'].append(combined['inventory_warning'])
        job.event('inventory.selected',limited=True,attempts=attempts,actions=len(reply['actions']))
    return combined,reply

def validate(m,bodies):
    prefix=m['id']+'_'
    by={b['id']:b for b in bodies if b['module']==m['id']}
    expected={prefix+a['child']:a for a in m['actions']}
    active={k for k,b in by.items() if b['joint']}
    require(set(expected)==active,'exact action IDs needed, missing '+str(sorted(set(expected)-active))+' extra '+str(sorted(active-set(expected))))
    free={k for k,b in by.items() if not b['joint'] and b['mass']}
    require(free=={prefix+n for n in m['loose']},'match loose root list exactly '+encode(m['loose']))
    if m.get('inventory_batches'):
        require([n for part in m['inventory_batches'] for n in part]==m['loose'],'batch inventory mismatch')
        for part in m['inventory_batches']:
            require(len(part)<=55 and all(prefix+n in free for n in part),'incomplete physical batch')
    for name,a in expected.items():
        b=by[name];j=b['joint']
        require(j['parent']==prefix+a['parent'] and j['type']==a['type'] and j['test']==a['test'] and
                j['hold']==(a['test']=='stroke') and j['requires']==[prefix+x for x in a['requires']],
                'wrong action, use '+encode(a)+' use action(child,requires=[doorFrame]) for bin')
        extent=max(abs(j['low']),abs(j['high']))
        require(b['mass'] and b['vis'] and b['shapes'],'missing geometry for '+name)
        if a['role']=='swivel':
            require(abs(j['axis'][2])>.99 and j['low']==-360 and j['high']==360 and not j['spring'],'free vertical seat swivel '+name)
        elif j['type']=='hinge':require(extent>=60,'door needs usable swing '+name)
        elif a['role']=='sliding':
            require(extent>=.05 and (abs(j['axis'][2])<.1 or abs(j['axis'][2])>.99),
                    'sliding leaf needs usable horizontal or vertical travel '+name)
        else:require(extent>=.05 and abs(j['axis'][2])<.1,'horizontal drawer or sliding leaf needs usable travel '+name)
    return len(expected)
