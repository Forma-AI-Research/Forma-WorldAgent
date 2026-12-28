"""Independent, short geometry programs written directly from one photograph."""
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import re,tempfile
import numpy as np
from .assembly import execute,build,by_id
from .common import dump,sha,encode,require,clean,Hold
from .brain import TEXT,INT,obj,array,RemoteError
from http.client import HTTPException
from .workshop import Workshop,source,enforce,ordinary
from .director import photometry
from . import fitting,clearance,interaction,enclosure,replanning,coordination,feedback
from .optics import guide
from .contacts import inspect
from .editable_parameters import manifest as parameter_manifest

PATCH=obj(reason=TEXT,edits=array(obj(first=INT,last=INT,code=TEXT),1,24))
REFIT=obj(reason=TEXT,edits=array(obj(first=INT,last=INT,code=TEXT),0,24))

def rewrite(previous,changes):
    """Edits refer to the original numbered file. Never execute code here."""
    lines=previous.splitlines();stop=len(lines)+1
    for row in sorted(changes['edits'],key=lambda x:-x['first']):
        a,b=row['first'],row['last']
        require(1<=a<=b<stop,'invalid or overlapping source edit')
        lines[a-1:b]=row['code'].splitlines()
        stop=a
    new=source('\n'.join(lines))
    require(new!=previous,'no source change')
    return new

def validate_inventory(m,data):
    if "actions" in m:interaction.validate(m,data["bodies"])
    if m.get('structures'):
        from .structure import branch_check
        missing=[p['piece'] for p in branch_check(data['bodies'],m) if not p['passed']]
        require(not missing,'Each named branch needs distinct solid geometry and contact shape on its assigned carrier. Use part(parent,name) for BOTH. Correct '+encode(missing))
    items=by_id(data)
    lights=data.get('lights',[])
    require(len(lights)==len({v['name'] for v in lights}),'give each area light a unique name')
    for field,role in [('loose','free'),('installed','fixed')]:
        for name in m[field]:
            k=m['id']+'_'+name
            require(k in items,'required independently modeled body missing '+name+' role '+role)
            b=items[k]
            require(not b['joint'] and bool(b['mass'])==(role=='free'),'wrong root mobility for '+name)
            require(b['vis'] and b['shapes'],'missing geometric or contact representation '+name)
    require(all(not any(v.get('type')=='wheel' for v in b['shapes']) or
            (b['joint'] and b['joint']['type']=='hinge' and len(b['shapes'])==1) for b in items.values()),
            'roller is only a single proxy for a revolving axle body')
    # An operator must not have to find a disembodied collision handle.
    for b in items.values():
        if b['mass']:
            require(any(v['t']!='text' for v in b['vis']),'body with text alone '+b['id'])

def physical_floor(data):
    c=Counter()
    for b in data['bodies']:
        if not b['mass']:continue
        if not b['joint']:c['free']+=1;continue
        j=b['joint']
        c[j['type']+'s']+=1
        if j['test']=='stroke':c['strokes']+=1
    return c

def prove_actions(before,after):
    lo=physical_floor(before);hi=physical_floor(after)
    require(not (lo-hi),'mechanisms lost on revision: '+str(dict(lo-hi)))
    old=by_id(before)
    for b in after['bodies']:
        if b['id'] not in old:continue
        prior=old[b['id']]['joint']
        if not prior:continue
        j=b['joint']
        require(j and prior['type']==j['type'] and prior['test']==j['test'],'changed action class '+b['id'])
        require(j['high']-j['low']>=.84*(prior['high']-prior['low']),'excessive range reduction '+b['id'])

def local_mesh(sc,path,count):
    """Cheap predictive mesh check using the same mathematical tessellator.
    Blender evaluation and the USD readback still run on assembled candidates."""
    from .geometry import triangulate
    data={};members=[]
    palette={m['name']:m for m in sc['palette']}
    for b in sc['bodies']:
        for mat,v,f,*_ in triangulate(b,palette,lambda _:None):
            key='m%d'%len(members);members.append(dict(body=b['id'],key=key,mat=mat))
            data[key+'v']=v;data[key+'f']=f
    dump(path/'meshes.json',members);np.savez(path/'meshes.npz',**data)
    return inspect(sc,path,count)

def thin_floor_edges(shell,material=None):
    """Find sub-mm applied strips over the floor, in assembled coordinates."""
    result=[]
    for o in shell['vis']:
        if material and o.get('mat')!=material:continue
        if o['t'] not in ('box','cyl','tube','mesh'):continue
        if o['t'] in ('tube','mesh'):
            v=np.asarray(o.get('pts',o.get('verts')))@np.asarray(shell['R']).T+shell['p']
            lo=v.min(0)-o.get('r',0.)
            hi=v.max(0)+o.get('r',0.)
        else:
            from .assembly import ext
            lo,hi=ext(shell,o)
        if (-.003<=lo[2]<=.001 and .000003<hi[2]<=.0025 and
            np.max(hi[:2]-lo[:2])>=.18 and np.min(hi[:2]-lo[:2])<.045):
            result.append(dict(surface=o['mat'],lo=np.round(lo,7).tolist(),hi=np.round(hi,7).tolist()))
    return result

def shell_diagnosis(a,b,issue):
    """Separate protruding finishes from low-hanging mobile geometry."""
    if issue.get('kind')!='MESH' or 'point' not in issue:return None
    shell,surface=(a,'surface_a') if a['module']=='shell' else (b,'surface_b')
    if abs(issue['point'][2])>.005:return None
    edges=thin_floor_edges(shell,issue.get(surface))
    if not edges:return None
    return ('Raised floor finish crosses a supported object as the placement gap closes. '
            'Keep structural floor at Z=0. Replace ALL raised linear markings on this surface with texture detail, '
            'no geometry above Z=0 for flush seams. Do not move the furniture. '+encode(edges[:4]))

def forecast(sc,path):
    """Low-cost pre-render assembly check, including the approach to support.

    Probe a *copy* of the initial poses as gravity closes the small placement
    gaps. A thin decoration protruding beyond the flat collider is a common
    contact that passes an inspection at the initial pose. There is still air
    between the solids in this estimate. No simulator poses or tests are set.
    """
    from .contacts import Boxes,Surfaces
    scan=local_mesh(sc,path,0)
    scan['mesh']='source tessellation without font geometry'
    items=by_id(sc)
    supports={e['body']:e['support'] for e in sc['placement_log']}
    shifts={}
    def drop(key,trail=()):
        if key in shifts:return shifts[key]
        if key in trail or key not in supports:return 0.
        parent=supports[key]
        if parent=='floor':return .00031
        if parent not in items:return 0.
        return .00037+drop(items[parent]['root'],(*trail,key))
    for key in supports:shifts[key]=round(drop(key),8)
    scan['approach_m']=shifts
    if not shifts:return scan
    boxes=Boxes(sc)
    poses=boxes.poses.copy()
    for i,k in enumerate(boxes.names):
        poses[i,2]-=shifts.get(items[k]['root'],0.)
    near=Surfaces(boxes,path).pairs(poses,boxes.dynamic)
    found={(e['a'],e['b']) for e in scan['initial']}
    scan['initial'].extend(dict(e,trial='closing support gap') for e in near if (e['a'],e['b']) not in found)
    scan['passed']=not scan['initial']
    return scan

def diagnostic(issues,sc,n=12):
    """Group repeated symptoms and put proxy evidence in body coordinates."""
    rows=[];items=by_id(sc)
    seen=set()
    for x in issues:
        k=x.get('id') or x.get('a')
        tag=(x['kind'],x.get('a',k),x.get('b'))
        if tag in seen:continue
        seen.add(tag)
        if 'a' in x:
            v={q:x[q] for q in ['kind','a','b','joint','first','last','depth_m','direction_move_b','point',
                          'surface_a','surface_b','trial'] if q in x}
            for key,ind in (('a','i'),('b','j')):
                if ind not in x:continue
                q=items[x[key]]['shapes'][x[ind]]
                v['local_'+key]=np.round([q['c'],q['s']],5).tolist()
        elif x['kind']=='DRAG':
            hits=x.get('attempts',[])
            b=items.get(k,{})
            v=dict(id=k,kind=x['kind'],need=x.get('requirement'),unit=x.get('unit'),mass=b.get('mass'),
                   friction=b.get('friction'),peaks=[None if a.get('peak') is None else round(a['peak'],5) for a in hits],
                   hit=any(a.get('raycast') for a in hits))
        elif x['kind']=='REST':
            v={q:x.get(q) for q in ('kind','id','mm','deg','root','dominant_at_peak')}
        else:v={key:val for key,val in x.items() if key not in ('detail','response','target')}
        rows.append(v)
    return encode(rows[:n])[:3800]

MANUAL="""Write ORIGINAL compact Python that constructs ONLY this subject from scratch. ASCII digits only. No imports, bpy, IO, getattr, dunders, external assets, comments or markdown. Execute at top level. Variables w,d,h = MAIN body allocated LOCAL width,depth,height in METRES; local bottom center O=(0,0,0), footprint X ±w/2 left to right, Y ±d/2 front to rear, +Z up. FRONT is -Y. Additional supported items extend ABOVE h. Do NOT repeat module yaw or origin. W,D,H=whole room. Positive rotation right-hand DEGREES (rx,ry,rz) or scalar yaw. Use math,random,sin,cos,radians,pi,tau,sqrt,range,enumerate,zip,list,tuple,dict,map,abs,min,max,round,sum,len,str,float,int,add(u,v),sub(u,v),mul(u,k). Functions/loops encouraged. ONLY these operators:
mat(name,'#RRGGBB',kind='paint',roughness=.5,metallic=0,scale=.45) returns local material string. Define EVERY material first. Names short ASCII identifiers. True albedos, metric map scale, kinds paint plaster concrete wood veneer planks tile stone metal brushed chrome plastic rubber fabric linen leather carpet ceramic glass screen light paper mirror sheer resilient seamed marble. 'marble' has sweeping diagonal veins; 'stone' has mottled mineral veins. 'resilient' has fine stipples without veins or grout. 'seamed' has the same finish with a single line of fine parallel sheet joints per repeat, scale=sheet pitch, grain sets direction. 'tile' has a visible SQUARE grout grid, only for actual tiles. 'sheer' is softly luminous translucent woven cloth.
body(name,xyz=O,mass=2,yaw=0,*,friction=.70,com=None,support='auto') returns dynamic frame. fixed(name,xyz=O,yaw=0) static. Match required body names EXACTLY. frame(b,p=O,rot=O) local construction frame. All centers in given frame. FULL sizes.
box(b,c,s,mat,r=.002,rot=O,col=True,grain='auto') bevel. trim(b,c,s,mat,r=.001,rot=O) visual only. cyl(b,c,r,h,mat,rot=O,col=True,bevel=.001,n=32) axis Z, OBB collider. soft(b,c,s,mat,rot=O,col=True,style='pillow',seam=None) sewn upholstered form, style seat/back/bolster/mattress/pad/puffed/pillow. ball(b,c,r,mat,col=False,rot=O) r=radius or 3 radii. beam(b,a,z,w,h,mat,r=.002,col=True) joins points. rod(b,a,z,r,mat,col=False,n=18). Visual only: tube(b,pts,r,mat,closed=False,smooth=True), ring(b,c,r,t,mat,rot=O), loft(b,levels,mat,n=32,power=2,caps=True) levels increasing (x,y,z,rx,ry), mesh(b,verts,faces,mat,smooth=False) CCW; label(b,c,text,height,mat,rot=(90,0,0)). proxy(b,c,s,rot=O) explicit box for visual-only items.
Every separate loose item uses body(), xyz relative MODULE even for support. Floor roots support='floor' and exact bottom 0. Stacked items pass supporting body frame as support= and bottom at supporting flat top +.0005. Low centered COM within object, kg. Supports must be broad, aligned and level. For small or thin articles align the lowest contact faces in a common plane with COM above them. Keep slender terminals on a stable resting face or combine with the carrier if permanently attached, never balance on an edge. Even 0.1mm visual penetration after settling fails. Never let trims project above a contact plane, or printed markings under it. Give each body realistic contact and pick shapes, flat stable pads. Geometry can overlap within ONE body. Different bodies incl links: no touching, no proxy OR mesh overlap, 3-7 mm gaps incl trims THROUGHOUT travel, 8mm around loose items. For soft forms match the photographed puff, fullness, corner pinch and lean, vary poses. Use soft(style='puffed') for loose stuffing with creases; e.g. 140-210mm real thickness for an adult head cushion. Use soft(style='bolster') for leaning. For textiles fitted over another body give a single stable pad collider and a sewn undulating top with creased sides, all geometry inside its bounds with a straight flat underside and level load areas. Do not pass a hem down through the sides of a different body. Use full-width deep backs, rounded thick edges, low-contact angled cushions leaning into their support with normal proportions. Keep level colliders at each contact; shape the VISIBLE slope with a noncolliding soft or mesh. soft includes matching piping; don't add a second exposed seam. Use type carpet with scale .65 to 1 for visible woven pile. Large dark displays need true glassy reflections (use screen, roughness ~.09-.15) and slim frames. Keep all supported bases clear and stable. No fake invisible supports. For broad stacked bodies expose some true perimeter edges for a side grasp. Never trap a loose solid between two overhanging layers. Solid geometry, richly match photo silhouette, colors, curvature, texture, exposed interiors, real manufacturing details; avoid blockouts. Build back, underside, working interiors and occluded structural members in real 3D. Use loops for repeated parts. Keep small repetitions light: use thin tapered mesh for foliage with branching stems, gradients and veins, NOT hundreds of spheres; avoid high-frequency microtubes. Avoid ANY coplanar overlays. Align contact faces with visible mesh exactly: supported accessories rest on level shapes, never on noncolliding visual trim. Test for visible overlap during the entire path. Flexible lines need continuous tangents and joined ends. Tethered wiring belongs to the frame it travels with. Keep wall-side plugs clear of architecture incl skirting. Loose cable: coil flat, multiple contact areas at z=0, COM above supported coil. Hung or socketed objects need real mounting. Match near objects first."""
MOTION="""hinge(parent,name,pivot,axis='Z',limits=(0,100),mass=1,*,damping=.85,stiffness=0,hold=True,yaw=0,com=None) returns CHILD frame at pivot. slide(parent,name,pivot,axis='Y',limits=(-.3,0),mass=1.6,*,damping=18,stiffness=0,hold=True,yaw=0,com=None). pivot/axis in parent, child geometry RELATIVE to pivot; names unique. Closed=0 inside limits. Active hold=True strokes MUST open and close under forces. Every operational control, finite adjustment and switch should use hold=True with |angles|<179. Count stroke tests in code before responding. hold=False only for passive rotation, rollers and articulated equipment, measures response. Realistic limits (hinge degrees within [-360,360], slide m). Every continuous rotation MUST use limits=(-360,360), hold=False. Never use a larger number. Low friction, small damping scaled with inertia. COM in body space. Never overlap the parent. Balance the entire subtree against gravity at rest. All upward lifts start at their LOWER stop (0,+travel); for small downward pushes use realistic return spring stiffness>=mass*55000 N/m. For hand-operated levers and horizontal pivots use balanced hubs at pivot, COM on axis, spring centered, two-sided limits if visible, avoid extreme damping. For one-sided arcs, gravity torque MUST press against closed stop: axis X torque=-mass*g*COM.y, axis Y torque=mass*g*COM.x. Serial links: align loaded COM under pivot. Hinged fronts at OUTERMOST edge, hinge left edge extends +X swings (-90,0), right extends -X (0,90), pivot on exterior face, gap behind entire panel to ALL casing. Infer what each open item reveals from its purpose and available space. Match visible and collision geometry to any real usable volume. Include equipment and mechanisms when appropriate. Avoid assuming all openings store objects. Keep supported accessories clear."""
SHELL="""Architectural author. Use world W,D,H, origin (0,0,0) front-left floor, X right, Y back. Rebuild photographed overhead design, wall features, trims, window openings, lamps and geometry of installed lights; respect separate assigned groups. Walls OUTSIDE [0,W]x[0,D]. For indoor scenes construct a closed, fully collidable volume. Four continuous boundary walls (including Y=0 behind the lens) carry the dominant wall finishes around unseen corners. Interior faces EXACTLY on boundary planes, box walls spanning full height through the plenum, roof slab underside H. A suspended finish below H is additional. Preserve only documented window and through passages with recesses/glazing. Do not put any solid behind a clear opening. In open landscapes avoid inventing walls. Floor one full collider top exactly Z=0. Keep skirting projection below .009. Use exact room variables for perimeter. Avoid broad unmotivated fill. Openings must show scenery depth, lit recesses or luminous diffusers, not solid flat rectangles. Preserve both reflected and direct views. Source power and exposure will be calibrated with real Cycles probes. Match placement, size, spread, color, gradient and shadow, avoid excessive number of emitters. ONE continuous floor with appropriate metric procedural texture, e.g. kind planks scale 2.1 with grain='y' instead of overlapping geometry. No manual coplanar flooring. Seams, grout, paint, welds and inlaid strips are part of the material. NEVER use a separate trim, tube or any raised mesh for markings on the floor. Even 0.1mm relief interferes with resting objects. Distinguish intentional seams from shadows. Thin linear seams alone do not imply a tile grid. Match mottling, scale, seam direction and frequency. Let light gradients, not excessive bump or floor patterns, describe broad plain surfaces. Inspect the upper image for exposed structure, branches, ducts and mounts. If present give them distinct believable routes at several depths. Shell must give area(name,c,target,power,size,color=(1,.97,.92)) independent lights, size width or pair, total watts, RGB linear [0,1]. Match natural gradients and bounced fill, approximate combined 7-14W per m² floor at EV0, avoid blown highlights. Use kind light for luminous panels, name 'emitter' only for intensely bright narrow fixtures. Put broad light .55m IN FRONT of window treatments facing horizontally into room, use pale luminous backing and glazing beyond opening. Never shine an emitter through cloth from within the material. Let drape group alone own all curtains, rails and bands. Keep window trim and bulkheads outside their allocated clearance. Only use exposed equipment overhead if confirmed. Match top perspective. Give differently located luminous surfaces their own distinct materials. Respect relative apparent heights and occlusion in the entire frame. Keep openings physically open through ALL walls, make bright exterior diffusers visible to the camera behind thin glazing. Model believable surface reflectance and gradients. Interior strips should be narrow and bright. Match the actual direction and shadow softness of each source."""
def image_ruler(plan,m):
    """Perspective scale / direction at subject center, in full image coordinates."""
    from .optics import project
    wh=np.array([1000.,1000./plan['aspect']])
    center=np.array(m['origin'])+np.array([0.,0.,.5*m['size'][2]])
    xyz=np.vstack([center,center+.1*fitting.turn(m['yaw_deg']).T])
    uv,depth=project(plan['camera'],xyz,wh)
    if depth.min()<.15:return None
    uv=1000*uv/wh
    return np.vstack([uv[0],uv[1:]-uv[0]]).round(1).tolist()

def context(plan,survey,m):
    k=m['id']
    fields=['id','title','evidence','shape_study','size','motion','loose','installed','min_free','min_hinges','min_slides','min_strokes','primary','box','details','structures','interiors']
    data={q:m[q] for q in fields if q in m}
    instruction=MANUAL
    if m.get('object_types'):
        data['object_types']=m['object_types']
        instruction+='\nPhysical types describe appearance and construction only. Use rigid geometry for all parts, including cloth and soft volumes. Preserve prescribed joints, mobility and counts regardless of labels.'
    if 'actions' in m:
        instruction+='\n'+interaction.ACTION_RULES+'\nFrozen actions ' + encode(m['actions']) + '. EXACT parent, child, type, test, requires. No other joints. Match exact loose list. The action list supersedes survey counts.'
        if m['actions']:instruction+='\n'+interaction.MOTION
        instruction+='\nPay attention to small props on supports. Use projected local basis and camera direction to reproduce visible edges, aspect ratios, contact and spacing of neighboring items. Keep contours and thin detail geometry on rigid carriers. Treat names as identifiers. Use a corrected close-up description if it supersedes a guess. Model distinctive surface relief and patterns when visible without inventing labels or extra joints.'
    elif m['min_hinges']+m['min_slides'] or k=='shell':instruction+='\n'+MOTION
    instruction+='\n'+('Use body for each loose name. Use fixed for each installed name. Meet all motion counts at minimum. Do not introduce other subjects. '+
                  'Each identifier should name exactly one real body; avoid combining anything loose.')
    if k=='shell':
        others=[[v['id'],v['title'],v['origin'],v['size'],v['yaw_deg']] for v in plan['modules'][1:]]
        instruction+='\n'+SHELL+'\nRoom,camera,upper recess,lighting,other authors '+encode(
            [plan['room'],plan['camera'],plan['recess'],survey['lighting'],others])+'\nArchitectural evidence and perimeter policy '+encode(plan.get('enclosure',{}))
    if m.get('interiors'):
        instruction+="""\nUse interiors as design hypotheses. Derive likely dimensions from each individual exterior, local walls and moving hardware. Revise estimates where geometry or ordinary use contradicts them. Construct the inside independently from the front, using plausible material, depth, functional fittings and reachable space if relevant. Avoid a painted recess or single block collider across an actual cavity. No invented contents, forced storage layout or fixed volume ratio. Confirm from another angle with the front open."""
    if m.get('structures'):
        instruction+="""
Your structures list is a frozen inventory of solid branches, independent of joint count. For each entry create branch = part(parentFrame,'exactName') and construct ALL its segments, housing and end tools using that frame or derived frame(branch,...) from mount to tip. A part is a named view of the SAME body at the SAME origin. No new body or joint. Give every branch substantial distinct 3D form and contact proxies within its visible profile. Include hidden sides, rear links, separate roots, complete sockets and opposite end tools even if occluded. Avoid overlapping duplicates and floating disconnected segments. Check in profile and from behind. Preserve actual pose, scale and mounting clearances. Include articulated geometry in the authored static pose."""
    if m['min_hinges']>=6 and 'actions' not in m:
        instruction+="""
For actual ground rollers ONLY: revolving child frame axis X, centered, use roller(child,width,radius,friction=.34) ONCE as sole collision cylinder, and visual cyl(...,rot=(0,90,0),col=False). Use separate drums with axle center at z=r, fork top bridge bottom higher than 2*r+.006, gap >.005 from fork on every side, orient whole assembly with parent frame. Design for the whole supported load. Extremely light wheels on a heavy mechanism make poor grips and increase sag. For human-scale rolling loads use substantial exposed hubs (typical radius .030-.034 m, width .018-.023 m, mass .09-.12 kg each with metal, forks .18-.22 kg). On heavier equipment (about 10kg+ supported per caster) allow .3-.5 kg metal fork and .16-.28 kg metal-core wheel. Healthy bearing trail .012-.017 m; orient for easy rolling with clearance. Modest bearing drag (~.0006 Nms/rad for a small drum, .006 for fork, both hold=False). Scale for actual product. Keep axles centered on their COM. All wheels touch floor evenly. For heavy spring-balanced serial joints use aligned axes and center mass inside links, gravity balance instead of locking. For working sliders carried on multi-joint chains keep the moving tips light and damping modest so the entire parent does not tilt under reaction. Rounded casings around joints must follow the actual profile. Fit shells to the links, leave working clearances; short exposed bearing stubs, real end tools, visibly curved and continuous flexible connections. Avoid generic stacked cylinders and stack-of-box substitutes."""
    if k!='shell':
        instruction+="""
The primary array names the bodies TOGETHER occupying w,d,h; fit these dimensions accurately, within ~4%. Do not rescale the main body to make room for floor layers like rugs or objects on top. Accessories are ADDITIONAL. Match 'box' of the primary only and 'details' for other bodies in FULL-PHOTO 0..1000 coordinates. Preserve the full silhouette including its depth. The crop is for shape and color only."""
        if 'actions' not in m and m.get('min_slides',0) and (not m.get('ground') or m['size'][2]>plan['room'][2]*.59):
            instruction+="""
Keep movements inside room and use separate tracks when appropriate. Build each manual slider on the fixed track independently, avoid serial sliders that move the carrier instead of the selected link. For sliding fabric: one independently drawn continuous folded surface per moving leaf, stagger separate tracks in depth and allow realistic travel inside allocated width. Avoid rigid segmented strips or arbitrary extra subdivisions, retain motion requirements. Vary pleats and spacing to match photo: sheer fabric usually has about 4-8 broad, shallow waves per m, denser at the gathered header with long transitions toward hem. Model translucent fabric with a SINGLE pleated sheet in kind sheer, no opaque lining. Give hems and folds real depth allowing window through; leave a gap below ceiling covers, above floor and forward of sill. Preserve transmission by using varying curvature and richly shaded folds, not extra layers."""
        eye=fitting.turn(m['yaw_deg']).T@(np.array(plan['camera']['p'])-m['origin'])
        instruction+='\nWorld footprint origin, yaw and wall (context ONLY) '+encode([m['origin'],m['yaw_deg'],m['wall']])
        instruction+='\nThe lens in YOUR LOCAL frame is at '+encode(eye.round(3).tolist())+'. Use that to deduce which face is visible. Match near and far edges, silhouette and overlaps. Pose any independent upper rotation to match photographed orientation. Substantial equipment: preserve actual contours, thickness, joints, cabling, markings and visible end tools at their observed positions relative to one another.'
        instruction+='\nFor layered or soft objects, read the height profile from contacts, shadow edges and the near and far rims. Build physical relief and weighed-down contact patches, tapered or rolled edges, seams and a few irregular folds when supported by the reference. Preserve the bearing area for each upper layer. Avoid merging visible layers or assigning them identical flat profiles. For slender objects, check both endpoints and the main length against the crop.'
        ruler=image_ruler(plan,m)
        if ruler:
            instruction+='\nProjected local (0,0,h/2), then screen DELTAS for +10cm X, Y, Z from there in full image 0..1000, v down: '+encode(ruler)+'. Use signs/scale to place distinctive details on the correct side.'
        if m.get('shape_study'):
            instruction+='\nInterpret the independent shape_study in the crop. Build the profile, characteristic curvature and details directly in geometry. Derive metric proportions from visible positions before coding.'
    from .spatial import brief as spatial_brief
    instruction+=spatial_brief(plan,m)
    return instruction+'\nAssignment '+encode(data)+replanning.brief(m)

def edit_context(plan,m):
    """Only the edit contract. The exact program is attached separately."""
    k=m['id']
    data={key:m[key] for key in ('id','size','loose','installed','primary','box','details','origin','yaw_deg','wall') if key in m}
    prompt="""Preserve this owner's geometry, names, hierarchy and supported items except for the requested changes. No imports, IO, new assets, bpy or comments. Use existing operations. Local metres: X right Y back Z up, FRONT -Y, O bottom center, w,d,h full main dimensions, W,D,H room. Positive rotations in degrees. Camera and module yaw are distinct. Keep scale and contact positions. No coplanar surfaces. Check visible and collision geometry of different bodies at rest and through motion. No invisible grips.
box(b,c,s,mat,r=.002,rot=O,col=True,grain='auto'), cyl(b,c,r,h,mat,rot=O,col=True,bevel=.001,n=32), soft(b,c,s,mat,rot=O,col=True,style='pillow',seam=None), beam(b,a,z,w,h,mat,r=.002,col=True), proxy(b,c,s,rot=O). Visual trim(b,c,s,mat,r=.001,rot=O), rod(b,a,z,r,mat,col=False,n=18), tube(b,pts,r,mat,closed=False,smooth=True), mesh(b,verts,faces,mat,smooth=False). frame(b,p=O,rot=O). mat(name,'#RRGGBB',kind='paint',roughness=.5,metallic=0,scale=.45). Define materials before use.
Fixed brief """+encode(data)
    if k=='shell':
        prompt+='\n'+SHELL+'\nBoundary, camera, upper recess '+encode([plan.get('enclosure'),plan['camera'],plan['recess']])
        prompt+='\nUse a finish suited to the source. resilient = fine speckle, seamed = similar with fine single-direction joints, tile = square grout, marble = branching veins. Match metric pitch and direction.'
    else:
        pose=np.asarray(m['origin'])+np.r_[plan.get('placement_fit',{}).get('offsets',{}).get(k,[0,0]),0.]
        eye=fitting.turn(m['yaw_deg']).T@(np.array(plan['camera']['p'])-pose)
        ruler=image_ruler(plan,dict(m,origin=pose.tolist()))
        prompt+='\nEye in local frame '+encode(eye.round(3).tolist())+'. Projected primary center and local +10cm X,Y,Z deltas (full image 0..1000, v down) '+encode(ruler)
    if m.get('actions'):
        spec=[[a['parent'],a['child'],a['role'],a['requires']] for a in m['actions']]
        prompt+='\nFrozen [parent,child,role,prerequisites]. Pivot-relative child coordinates. Retain full travel, grasp surfaces and working clearance '+encode(spec)
    if m.get('interiors'):
        prompt+='\nOpened design hypotheses, reassess against real purpose, materials and measurements. No assumed storage or fixed capacity. '+encode(m['interiors'])
    if m.get('structures'):
        prompt+='\nPreserve every part(parent,name) frame with both geometry and proxies, including hidden branches '+encode([[p['parent'],p['name'],p['description']] for p in m['structures']])
    return prompt+replanning.brief(m)

def dispatch_edits(requests,moved,colors,counts,final,fields,*,attempted=(),prominence=None,joint=None):
    """Do not pay an author to move a whole assembly or to repeat an
    applied material edit. Never filter an omission or functional defect."""
    pending={};direct={}
    for k,rows in requests.items():
        routed=[];tasks=[]
        for f in rows:
            typ=f.get('remedy','shape')
            simple=(typ=='placement' and k in moved) or (typ=='finish' and k in colors)
            if simple and f['severity']!='critical' and not f.get('joint') and not f.get('replan'):
                routed.append(typ)
            else:tasks.append(f)
        if routed:direct[k]=sorted(set(routed))
        if tasks:pending[k]=tasks
    def priority(k):
        rows=pending[k]
        score=sum({'critical':4,'major':2,'minor':1}[f['severity']] for f in rows)
        size=(prominence or {}).get(k,0.)
        debt=max([r.get('debt',0) for r in rows] or [0])
        recurrent=any(r.get('prior_effect') for r in rows)
        proposed=any(r.get('replan') or r.get('metric')=='identity' for r in rows)
        linked=any(r.get('joint') for r in rows)
        has_major=any(r.get('original_severity',r['severity'])=='major' for r in rows)
        # Repeated small defects eventually outrank a freshly noticed cosmetic
        # one. Replaying one failed attempt never gives it an extra slot.
        ignored=debt>=2 and not counts['view:'+k]
        score=min(score,6)+min(1.6,size*13.)+min(4,debt)*1.2+1.5*recurrent+4.*ignored
        return (not any(f['severity']=='critical' for f in rows),not(k=='shell' and fields),
                not any(f.get('remedy')=='opened' for f in rows),k in attempted,
                not proposed,not linked,not (has_major or debt>=2),
                -score,counts['view:'+k])
    order=sorted(pending,key=priority)
    urgent={k for k in order if any(f['severity']=='critical' or f.get('remedy')=='opened' for f in pending[k])}
    if fields and 'shell' in order:urgent.add('shell')
    # With high-visibility unresolved silhouettes reserve a further author
    # alongside the environment. Do not spend it twice on the same parent.
    important=[k for k in order if k not in urgent and k not in attempted and
               (prominence or {}).get(k,0.)>=.022 and
               any(f['severity']=='major' and f.get('remedy')=='shape' for f in pending[k])]
    count=min(4,max(2 if final else 3,len(urgent),3 if len(important)>=2 else 0))
    selected=order[:count]
    if joint and set(joint)<=set(pending) and set(joint).intersection(selected):
        protected=urgent|{k for k in order if any(f.get('replan') or f.get('remedy')=='opened'
                                                 for f in pending[k])}
        protected.intersection_update(selected)
        group=set(joint)|protected
        if len(group)<=4:
            count=max(count,len(group))
            selected=[k for k in order if k in group]+[k for k in order if k not in group][:count-len(group)]
        else:
            # Leave the pair for a later round. An ordinary single-owner
            # critical repair may still run without a joint placement change.
            selected=[k for k in selected if k not in joint or k in protected]
    return {k:pending[k] for k in selected},direct,[k for k in order if k not in selected]

def matched_repair(photo,root,k,target,actual):
    """One pair at the same scale. Use the existing matched view first."""
    from .focus import view_pair
    from .planning import crop
    pair=view_pair(root,k)
    if all(path.is_file() for _,path,_ in pair):return pair
    if actual:
        region=np.r_[np.minimum(target[:2],actual[:2]),np.maximum(target[2:],actual[2:])]
        try:
            pair=[]
            for label,path,suffix in [('SOURCE',photo,'src'),('CANDIDATE',root/'reference.png','render')]:
                dest=root/'repair_views'/(k+'_'+suffix+'.png')
                pair.append(('Matched '+label+' owner and context',crop(path,dest,region,.20),1030))
            return pair
        except ValueError:pass
    return [('Uncropped source',photo,1360),('Uncropped candidate',root/'reference.png',1360)]


def length(m):
    n=m['min_free']+m['min_hinges']+m['min_slides']
    if m['mode']=='shell':return 3300,6800
    extra=620 if m.get('shape_study') else 0
    if m.get('profile')=='irregular' and m.get('shape_study'):extra+=820
    extra+=min(1650,500*len(m.get('structures',[])))
    if any(a['role'] in ('door','sliding','drawer') for a in m.get('actions',[])):extra+=360
    if any(a['role']=='bin' for a in m.get('actions',[])):extra+=560
    return min(4520,1620+152*n+extra),min(8200,3880+260*n+extra)

class Studio(Workshop):
    def __init__(self,*args):
        super().__init__(*args)
        self.first={};self.encoded={};self.adjustments=Counter()
        self.plan['local_fit']={};self.plan['finishes']={}
        self.plan['goal_xy']={};self.plan['clearances']={};self.plan['margins']={};self.plan['match_primary']=True
        self.workers=6
        self.deferred=None
        self.serial=Counter();self.contract_issues={}
        self.feedback=feedback.Journal(self.job)
    def pictures(self,k):
        if k=='shell':return [('Original photo',self.photo,1750)]
        from .source_details import owner_images
        return [('Assigned detail',self.job.root/'analysis/crops'/(k+'.png'),1120),
                *owner_images(self.job.root/'analysis/closeups',k),
                ('Room for context',self.photo,790)]
    def author_all(self):
        def author(m):
            k=m['id'];goal,cap=length(m)
            self.job.event('module.start',module=k,total=len(self.plan['modules']))
            prompt=context(self.plan,self.survey,m)+f'\nAim for {goal} tokens of concise, complete Python source. Return only executable code.'
            if k=='shell' and self.plan.get('actions_frozen',False):
                from .light_observation import luminous_strokes
                from .field_review import read_rgb
                wh=(1152,round(1152/self.plan['aspect']))
                markers=luminous_strokes(read_rgb(self.photo,wh))
                if markers:
                    prompt+='\nObserved bright line centres, FULL frame xy 0..1000, width per 1000 long-side pixels. Match only if consistent with actual architecture: a reflection or clipped edge is not an extra light. Align its carrier, attachments and area source together. '+encode(markers)
            code=source(self.brain.ask('author_'+k,prompt,self.pictures(k),tokens=cap,
                                        effort='medium' if (m.get('shape_study') or goal>3000) else 'low'))
            self.compile(k,code,'per-object source from original photograph')
        # Sort largest first so the critical path starts early. Each local
        # compiler reads only the frozen brief for that subject.
        self.parallel(author,sorted(self.plan['modules'],key=lambda m:-length(m)[1]))
        self.plan['local_fit']={m['id']:self.plan['local_fit'][m['id']] for m in self.plan['modules']}
        self.job.event('programs.fresh',total=len(self.modules),source_hashes={k:sha(self.base/k/('v%03d'%self.versions[k])/'input/build.py') for k in self.modules})
    def parallel(self,fn,tasks):
        from concurrent.futures import as_completed
        if not tasks:return
        with ThreadPoolExecutor(max_workers=min(len(tasks),self.workers)) as pool:
            pending=[pool.submit(fn,t) for t in tasks]
            try:
                for future in as_completed(pending):future.result()
            except BaseException:
                for future in pending:future.cancel()
                raise

    def identity(self,m):
        return encode([m['origin'],m['yaw_deg'],m['size'],self.plan['room'] if m['mode']=='shell' else None])

    def edit_code(self,k,old,diagnosis,pics=(),*,allow_repack=False):
        m=self.module(k);why=clean(diagnosis)[:4500]
        code='\n'.join(f'{n}|{s}' for n,s in enumerate(old.splitlines(),1))
        prompt="""Repair a single modeling program. Exact, minimal LINE edits in original file coordinates. Each first,last is inclusive, 1-based; no overlaps. Supply replacement text without line labels, preserve indentation. Empty code deletes lines. Retain geometry detail, all independent bodies, motion class and range; never immobilize or delete a part. Resolve the actual cause incl identical copies. Centimeters are .01m. Measured directions are WORLD for moving b relative to a, local_a/b are [center,size] relative to THAT body. first/last are stroke positions. Camera roll and module yaw differ. Do not confuse rotated pivot-local coordinates with module local. Re-check arithmetic. Explain in English using at most 40 characters.
"""
        if pics:
            prompt+=edit_context(self.plan,m) if 'actions' in m else context(self.plan,self.survey,m)
        else:
            # A physical or syntax correction already has the exact API usage
            # in the numbered source. Supply only the relevant conventions.
            fields=['size','loose','installed','min_hinges','min_slides','min_strokes','yaw_deg','origin']
            prompt+="Local O bottom center (X right Y back Z up), sizes w,d,h in m FULL extent, W,D,H room; angles degrees. Use only calls already shown or proxy(b,c,s,rot=O). box/cyl/soft/beam collide by default; trim/loft/rod/tube are visual only. No imports. Use ASCII numbers. No changes to other accessories. "+encode({q:m[q] for q in fields if q in m})
            if 'actions' in m:
                prompt+='\nExact actions '+encode(m['actions'])+' no extra motions. '+(interaction.MOTION if m['actions'] else '')
            elif m['min_hinges'] or m['min_slides']:prompt+='\n'+MOTION
            if m.get('interiors'):prompt+='\nRetain plausible opened construction and clearances '+encode(m['interiors'])
            if m.get('structures'):
                prompt+='\nUse part(parentFrame,exactName) frame for complete branches with real geometry and contact proxies.'+encode(m['structures'])
            if 'NameError' in why or 'TypeError' in why:prompt+='\n'+MANUAL
        prompt+='\nNumbered source:\n'+code+'\nEvidence:\n'+why
        if self.history[k]:prompt+='\nRecent fixes '+encode(self.history[k][-3:])
        if not pics:
            prompt+='\nNo new photo interpretation needed. Retain existing styling, solve specified issues only.'
        optional=bool(pics and allow_repack)
        for attempt in range(2):
            changes=self.brain.ask('edit_'+k,prompt,pics,REFIT if optional else PATCH,effort='high' if 'actions' not in m and pics and self.adjustments['view:'+k]>1 else ('medium' if pics or attempt else 'low'),
                                   tokens=5100 if pics else 2850)
            if optional and not changes['edits']:
                self.job.event('placement.repack_only',module=k,reason=changes['reason'][:160])
                return old
            try:
                result=rewrite(old,changes)
                self.history[k].append(changes['reason'][:200]);return result
            except ValueError as err:
                self.job.event('patch.unmatched',module=k,cause=str(err)[:150])
                prompt+='\nLast patch invalid: '+str(err)+' Use only original bounded line ranges.'
        raise Hold('invalid program changes for '+k)

    def compile(self,k,code,reason):
        m=self.module(k)
        best=None
        attempts=getattr(self.job,'limits',{}).get('module',4)
        for attempt in range(attempts):
            self.serial[k]+=1;v=self.serial[k]
            dest=self.base/k/('v%03d'%v)
            dump(dest/'request.json',dict(reason=reason[:4800],authority='author_'+k,attempt=attempt+1,
                   origin=m['origin'],yaw=m['yaw_deg'],size=m['size']))
            self.job.event('module.candidate',module=k,version=v,attempt=attempt+1)
            observed=None
            try:
                data=execute(self.job,m,code,self.plan['room'],dest)
                if k=='shell':
                    boundary=enclosure.complete(data,self.plan['room'],self.plan.get('enclosure',{}))
                    dump(dest/'completion.json',boundary)
                    if boundary['applied']:dump(dest/'compiled.json',data)
                counts=enforce(self.plan,m,data,check_inventory=False)
                contract_issue=''
                try:
                    enforce(self.plan,m,data)
                    if k in self.first:prove_actions(self.first[k],data)
                except ValueError as exc:
                    contract_issue=clean(str(exc))[:650]
                sc=build(self.plan,{k:data})
                log,sc=clearance.fit_joints(sc)
                with tempfile.TemporaryDirectory(dir=dest) as tmp:
                    # Both rigid motion and tessellation are checked locally
                    # before paying for a full render of a known collision.
                    preflight=local_mesh(sc,Path(tmp),25)
                issues=ordinary(sc,preflight)
                loads=clearance.static_loads(sc)
                balance=clearance.balance_check(sc)
                dump(dest/'preflight.json',dict(counts=counts,corrections=log,local=issues,gravity=loads,balance=balance,inventory=contract_issue))
                score=(not contract_issue,-len(issues)-len(loads)-len(balance),-sum(i.get('depth_m',0.) for i in issues))
                if best is None or score>best[0]:
                    best=(score,v,dest,code,data,counts,log,issues,contract_issue)
                if issues and not (contract_issue or loads or balance):observed=(sc,issues)
                if contract_issue or issues or loads or balance:
                    errors=[contract_issue] if contract_issue else []
                    if balance:
                        errors.append('Resting COM projects beyond its supporting contact polygon. Align real contact faces and distribute mass over a stable base, preserve actual shape, no invisible grips. '+encode(balance[:5]))
                    if loads:
                        errors.append('Gravity moves these loaded joints away from zero. Balance at rest. Suggested COM delta is for ENTIRE loaded subtree, in joint local frame. Keep true mass, travel, mobility, build balanced hubs or an appropriate spring. '+encode(loads[:8]))
                    if issues:
                        errors.append('Predicted local collision. Give clearance, including visual details and proxies. '+
                                      diagnostic(issues,sc)+'\nAutomatic seating '+encode(sc['placement_log'])[:650])
                    raise ValueError('\n'.join(errors))
                break
            except (ValueError,KeyError,TypeError,IndexError,ArithmeticError) as ex:
                msg=clean(str(ex))[:4800]
                dump(dest/'rejected.json',dict(diagnostic=msg))
                self.job.event('module.rework',module=k,version=v,problem=msg[:380])
                if attempt+1==attempts:break
                try:
                    router=getattr(self,'router',None)
                    proposed=None
                    if router and observed and attempt+2<attempts:
                        proposed=router.local(k,code,*observed,attempt,msg)
                    if proposed:code=proposed
                    else:
                        if router:self.job.event('repair.applied',module=k,level=3,kind='program edit',stage='module')
                        code=self.edit_code(k,code,msg)
                except (Hold,ValueError,RemoteError,OSError,HTTPException):
                    if best:break
                    raise
                reason=msg
        if not best:
            raise ValueError('no executable module after local corrections: '+k+' '+msg[:350])
        score,v,dest,code,data,counts,log,issues,issue=best
        if issue and k in self.modules and not self.contract_issues.get(k):
            raise ValueError('would lose existing object or action: '+issue)
        if getattr(self,'router',None):dump(dest/'editable_parameters.json',parameter_manifest(code))
        self.versions[k]=v
        self.contract_issues[k]=issue
        self.job.event('module.selected',module=k,version=v,attempts=attempt+1,score=score,issue=issue)
        self.codes[k]=code;self.modules[k]=data
        self.first.setdefault(k,data)
        self.plan['local_fit'][k]=log
        self.encoded[k]=self.identity(m)
        self.job.event('module.accepted',module=k,version=v,sha256=sha(dest/'input/build.py'),
                      counts=counts,source='photo_program',local_open=len(issues),alignments=len(log))

    def patch(self,k,request,extra=(),full=False,*,allow_repack=False):
        if getattr(self,'router',None) and k in self.router.routes:self.router.routes[k]['level']=3
        if getattr(self,'router',None):
            self.job.event('repair.applied',module=k,level=3,kind='module reconstruction',stage=getattr(self.router,'stage','module'))
        pics=list(extra) if full and extra else ([*self.pictures(k),*extra] if extra else [])
        if allow_repack:
            request='Return edits=[] if this owner needs only a change of placement. '+request
            code=self.edit_code(k,self.codes[k],request,pics,allow_repack=True)
            if code==self.codes[k] and self.identity(self.module(k))==self.encoded[k]:return
        else:code=self.edit_code(k,self.codes[k],request,pics)
        self.compile(k,code,request)

    def scene(self,root):
        plan=self.plan
        for m in plan['modules']:
            k=m['id']
            if self.identity(m)!=self.encoded[k]:
                self.compile(k,self.codes[k],'updated placement from review')
        scheduler=getattr(self,'schedule',None)
        if scheduler and scheduler.base:
            from .dependency_graph import changes,snapshot
            updated=changes(scheduler.base,snapshot(self))
            if 'camera' in updated or 'shell' in updated or any(v==3 for v in updated.values()):
                plan.pop('visibility_checked',None)
            if 'shell' in updated:plan.pop('camera_registered',None)
        fit=clearance.pack(plan,self.modules,getattr(self,'assembler',None))
        registration=None
        if plan.get('actions_frozen',False) and not plan.get('visibility_checked'):
            # Use actual frontmost triangles at image borders. Repack before
            # changing any real assembly and before the first exposure meter.
            from .visibility import recover
            test_plan=dict(plan,placement_fit=fit)
            test_plan.pop('photometry_fit',None)
            probe=clearance.assemble(test_plan,self.modules)
            with tempfile.TemporaryDirectory(dir=self.job.root) as tmp:
                local_mesh(probe,Path(tmp),0)
                registration=recover(test_plan,probe,Path(tmp))
            plan['visibility_checked']=True
            if registration['proposals']:
                for name,row in registration['proposals'].items():
                    plan['goal_xy'][name]=row['goal']
                fit=clearance.pack(plan,self.modules,getattr(self,'assembler',None))
            self.job.event('visibility.fitted',revision=root.name,proposals=registration['proposals'])
        growth=fit['extension']
        if max(growth)>.00001:
            # Only the missing extent of an estimated room can grow. Every
            # subject retains its originally authored size and full stroke.
            plan['room']=[*[round(x+y+.00002,6) for x,y in zip(plan['room'],growth)],plan['room'][2]]
            shell=plan['modules'][0];shell['size']=plan['room']
            self.compile('shell',self.codes['shell'],'room clearance, retain architecture')
        plan['placement_fit']=fit
        if getattr(self,'assembler',None) and not plan.get('camera_registered'):
            from .spatial import register
            # The camera probe must never consume the preceding pose's meter.
            # The production pass below validates the signature or measures anew.
            probe_plan=dict(plan)
            probe_plan.pop('photometry_fit',None)
            self.assembler.registration=register(plan,clearance.assemble(probe_plan,self.modules))
            plan['camera_registered']=True
        self.job.event('assembly.placed',revision=root.name,fit=fit)
        measured=deepcopy(plan)
        for m in measured['modules'][1:]:
            delta=fit['offsets'].get(m['id'],[0.,0.])
            m['origin']=[a+b for a,b in zip(m['origin'],[*delta,0.])]
        fitting.rig(measured);plan['views']=measured['views']
        if 'review_views' in plan:plan['views']=plan['review_views']
        root.mkdir(exist_ok=False,parents=True)
        if registration:dump(root/'visibility_fit.json',registration)
        guide(self.photo,plan['camera'],plan['room'],root/'packed.png',measured['modules'][1:])
        if getattr(self.job,'accelerated',False):
            from . import lighting
            previous=plan.pop('photometry_fit',None)
            unlit=clearance.assemble(plan,self.modules)
            if getattr(self.job,'limits',None) or not clearance.measure(unlit,51)[0]:
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    scan=forecast(unlit,Path(tmp))
                dump(root/'forecast.json',scan)
                self.job.event('assembly.forecast',revision=root.name,passed=scan['passed'],
                               conflicts=len(scan['initial']),sha256=sha(root/'forecast.json'))
                if scan['passed'] or getattr(self.job,'limits',None):
                    if previous and previous['signature']==lighting.signature(unlit):
                        plan['photometry_fit']=previous
                    else:
                        plan['photometry_fit']=lighting.measure(self.job,root,unlit,self.photo)
                        plan['exposure']=plan['photometry_fit']['exposure']
                elif previous:
                    # No static render of a known invalid assembly. Preserve a
                    # prior probe for comparison only if the scene still matches.
                    if previous['signature']==lighting.signature(unlit):plan['photometry_fit']=previous
            if 'photometry_fit' in plan:dump(root/'lighting.json',plan['photometry_fit'])
        sc=super().scene(root)
        from .alignment import measure
        checks=measure(plan,sc)
        counts={m['id']:sum(1 for b in sc['bodies'] if b['module']==m['id'] and b['joint']) for m in plan['modules']}
        issues={k:v for k,v in self.contract_issues.items() if v}
        if plan.get('inventory_warning'):issues['inventory']=plan['inventory_warning']
        if plan.get('enclosure'):
            enclosure_check=enclosure.inspect([b for b in sc['bodies'] if b['module']=='shell'],plan['room'],plan['enclosure'])
            enclosure_check['survey']=plan['enclosure']
            path=self.base/'shell'/('v%03d'%self.versions['shell'])/'completion.json'
            if path.is_file():
                from .common import read
                enclosure_check['applied']=read(path)['applied']
            dump(root/'enclosure.json',enclosure_check)
            if not enclosure_check['passed']:
                issues['shell']='Restore full visible AND collision boundaries for '+str([k for k,r in enclosure_check['faces'].items() if not r['passed']])
        if plan.get('actions_frozen',False):
            for m in plan['modules']:
                try:interaction.validate(m,sc['bodies'])
                except ValueError as exc:issues[m['id']]=clean(str(exc))[:600]
        dump(root/'coverage.json',dict(actions=counts,projections=checks,issues=issues,passed=not issues))
        self.job.event('coverage.measured',revision=root.name,projections=len(checks),actions=sum(counts.values()),issues=issues)
        dump(root/'projection_check.json',{m['id']:clearance.projection(sc,m,plan['camera'],plan['aspect'])
                                           for m in plan['modules'][1:]})
        return sc

    def address(self,sc,issues,images=(),limit=6):
        """Deduplicate faults by owner, use measured separation before editing."""
        items=by_id(sc);queue=defaultdict(list);space={}
        for problem in issues:
            k=problem.get('id')
            if 'a' not in problem or 'b' not in problem:
                key=items[k]['module'] if k in items else problem.get('module')
                if key in self.modules:queue[key].append(problem)
                continue
            a,b=[items[problem[q]] for q in ('a','b')]
            x,y=a['module'],b['module']
            if x==y:queue[x].append(problem);continue
            pair='|'.join(sorted([x,y]));moving=items.get(problem.get('joint'))
            z=problem.get('direction_move_b',[0,0,0])[2]
            if not problem.get('trial') and self.adjustments[pair]<2 and abs(z)<.85 and (
                      'shell' not in (x,y) or problem['kind']=='OBB'):
                space[pair]=max(space.get(pair,0),max(.018,problem.get('depth_m',0)+.009))
                continue
            if x=='shell' or y=='shell':
                key=y if x=='shell' else x
                advice=shell_diagnosis(a,b,problem)
                if advice:
                    key='shell'
                    problem=dict(problem,advice=advice)
                elif self.adjustments['source:'+pair]>=2 or self.adjustments[pair]>2:
                    key='shell'
            elif moving:key=moving['module']
            else:key=x if a['mass'] and (not b['mass'] or a['mass']<b['mass']) else y
            queue[key].append(problem)
        repeated=set()
        for problems in queue.values():
            for p in problems:
                if 'a' in p and 'b' in p:
                    repeated.add('|'.join(sorted(items[p[i]]['module'] for i in ('a','b'))))
        self.adjustments.update('source:'+pair for pair in repeated)
        if space:
            for pair,width in space.items():
                gaps=self.plan['clearances']
                if 'shell' in pair.split('|'):
                    k=next(k for k in pair.split('|') if k!='shell')
                    affected=self.plan['margins'].setdefault(k,[0.]*4)
                    bset=[b for b in sc['bodies'] if b['module']==k]
                    xyz=np.vstack([clearance.cloud(b)@np.array(b['R']).T+b['p'] for b in bset])
                    dist=np.r_[xyz.min(0)[:2],np.array(self.plan['room'][:2])-xyz.max(0)[:2]]
                    axis=int(np.argmin(dist))
                    affected[axis]=round(min(.40,max(affected[axis],float(dist[axis]))+width),6)
                else:gaps[pair]=round(min(.36,gaps.get(pair,0.)+width),6)
                self.adjustments[pair]+=1
            self.job.event('clearance.requested',pairs=space)
            if getattr(self,'router',None):self.job.event('repair.applied',level=1,kind='separation',pairs=space)
        if not queue and not space:raise Hold('no owner of measured fault')
        def repair(entry):
            k,all_issues=entry
            interesting=[]
            for f in all_issues:
                for q in ('a','b','id'):
                    item=items.get(f.get(q))
                    if not item:continue
                    other=item['module']
                    if other!=k and other not in interesting:interesting.append(other)
            context_=[]
            for other in [k,*interesting]:
                m=self.module(other)
                offset=self.plan['placement_fit']['offsets'].get(other,[0,0])
                context_.append([other,m['origin'],m['yaw_deg'],offset])
            task="""Correct actual independent measurements. REST is drift over 1200 steps (<2mm and <1deg); examine support, low COM, gravity loads and upstream joints. DRAG needs leverage, clear collision shape and realistic damping. Check whether dragging a child also pulls its sliding parent in the same direction, reducing RELATIVE travel. Prefer independent tracks on a grounded rail with genuine clearance. For very light rollers with a confirmed hit but little movement check wheel and fork mass under load, use actual metal hubs instead of very light ones. roller(child,width,radius,friction=.34) controls tire contact, changing root friction won't affect wheels. FORCE_TRAVEL requires real force opening/return and a stable parent. If a force cannot move a horizontal lever despite successful drag, build a balanced hub near its pivot with COM on axle, clearance from adjacent links, even friction, modest damping, maximize leverage and preserve stroke. RESPONSE = passive external measured movement. Keep physically openable geometry. Do NOT edit tests. Group origin, yaw, and additional XY placement: """+encode(context_)+'\n'+diagnostic(all_issues,sc)
            notes=list(dict.fromkeys(x['advice'] for x in all_issues if 'advice' in x))
            if notes:task+='\n'+'\n'.join(notes[:2])
            self.job.event('rework.assigned',module=k,issues=len(all_issues),category=all_issues[0]['kind'],guidance=notes[:2])
            if self.deferred is None:
                router=getattr(self,'router',None)
                if router and router.physics(k,all_issues,images):return
                self.patch(k,task)
            else:self.deferred[k]=task
        self.parallel(repair,sorted(queue.items(),key=lambda v:-len(v[1]))[:limit])

    def tune(self,review,root,sc,final):
        plan=self.plan
        if review['passed']:
            self.job.event('vision.confirmed',revision=root.name)
            return
        router=getattr(self,'router',None)
        if router:review=router.prepare(review,plan,sc)
        tones=photometry(self.photo,root)
        old=plan['exposure'];delta=tones['exposure_delta_ev']
        if review['change_exposure']:
            adv=fitting.clamp(review['exposure']-old,-1.36,1.36)
            delta=.58*delta+.42*adv
        if 'photometry_fit' in plan:
            # One small trim if the actual high-resolution view differs.
            # Rebuilding any source invalidates the fit and measures it afresh.
            delta=fitting.clamp(delta*.54,-.23,.23)
            if abs(delta)>.055:
                plan['exposure']=round(fitting.clamp(old+delta,-4.2,3.),4)
                plan['photometry_fit']=dict(plan['photometry_fit'],exposure=plan['exposure'])
        elif abs(delta)>.035:plan['exposure']=round(fitting.clamp(old+delta,-3.,3.),4)
        if review['change_camera']:
            c=plan['camera'];proposal=review['camera']
            for k,d in zip(fitting.ANGLES,[1.42,1.30,.65,3.2]):
                c[k]=fitting.clamp(proposal[k],c[k]-d,c[k]+d)
            c['p']=[fitting.clamp(fitting.clamp(x,v-.13,v+.13),.08,size-.09) for x,v,size in zip(proposal['p'],c['p'],plan['room'])]
        colors={m['name'] for m in sc['palette']}
        for patch in review['palette_edits']:
            if patch['material'] in colors and re.fullmatch('#[a-fA-F0-9]{6}',patch['color']):
                plan['finishes'][patch['material']]=dict(color=patch['color'],metallic=fitting.clamp(patch['metallic'],0.,1.),
                                      roughness=fitting.clamp(patch['roughness'],.025,1.))
        tuning={}
        if plan.get('actions_frozen',False) and (root/'surface_check.json').is_file():
            from .field_control import refine
            tuning=refine(plan,sc,root,review)
            self.job.event('finishes.fitted',revision=root.name,changes=tuning)
        moved=set()
        for change in review.get('moves',[]):
            k=change['id']
            if k not in self.modules or k=='shell':continue
            delta=np.clip([change['dx'],change['dy']],-.26,.26)
            current=plan['placement_fit']['offsets'].get(k,[0.,0.])
            plan['goal_xy'][k]=np.clip(delta+current,-.79,.79).round(5).tolist()
            if self.module(k)['wall']=='free':self.module(k)['yaw_deg']=float(np.clip(change['yaw_deg'],-360,360))
            moved.add(k)
        actions_frozen=plan.get('actions_frozen',False)
        requests=defaultdict(list)
        all_rows=defaultdict(list)
        findings=self.feedback.prioritize(root,plan,review['findings']) if actions_frozen else review['findings']
        for f in findings:
            if f['module'] not in self.modules:continue
            all_rows[f['module']].append(f)
            if f['severity']!='minor':requests[f['module']].append(f)
        if router:
            for omission in review.get('missing',[]):
                k=omission.get('module') if isinstance(omission,dict) else None
                if k in self.modules:
                    requests[k].append(dict(module=k,severity='critical',metric='missing',target='primary',
                        remedy='shape',evidence=omission.get('evidence',''),fix=omission.get('fix','Restore visible missing detail')))
        redesign={}
        for item in review.get('replans',[]) if actions_frozen else ():
            k=item['module']
            if k not in self.modules:continue
            old_m=redesign.get(k,self.module(k))
            nxt=replanning.propose(old_m,item)
            if not nxt or nxt==old_m:continue
            redesign[k]=nxt
            requests[k].append(dict(module=k,remedy='shape',severity='major',replan=True,
                         target=item['target'],evidence=item['evidence'],fix=item['structure']))
        links=review.get('blocked',[])
        if actions_frozen and moved:
            from .common import read
            original=read(root/'plan.json')
            explicit=coordination.trace_placement(sc,original,root,{k:plan['goal_xy'][k] for k in moved})
            links=explicit+[v for v in links if v['owner'] not in moved]
        link=coordination.select(links,all_rows,moved,self.adjustments) if actions_frozen else None
        related=(link['owner'],link['neighbor']) if link else ()
        for k in related:
            requests[k].append(dict(module=k,remedy='shape',joint=True,severity='major',
                      evidence='Alignment blocked',fix='Correct the pair in shared coordinates.'))
        if not requests and not moved and not review['palette_edits'] and not review['change_camera']:
            for f in review['findings']:
                if f['module'] in self.modules:
                    requests[f['module']].append(f);break
        physical=self.deferred or {}
        self.deferred=None
        def retouch(entry):
            k,rows=entry
            if not rows:
                self.patch(k,physical[k])
                return
            task='Independent visual inspection. Adjust this real 3D build for likeness, retain ALL kinematic freedoms, consider occupied volumes and fitted location. '+encode(rows)
            if k in active_pair:
                task+=coordination.guidance(link,plan)
            if k in changed_plans:
                task+='\nBuild the revised interpretation now. Use the new dimensions once. Explicitly update constants, branch geometry and dependent pivots that do not follow w,d,h.'
            if any(f.get('debt') for f in rows):
                task+='\nRecurrent observations. Check the indicated axis or contour in the named band. A code change outside that area will leave the discrepancy unchanged.'
            if k=='shell' and (root/'surface_check.json').exists():
                from .common import read
                task+='\nMeasured frame fields. Compare smoothness, luma and high frequency energy to the reference. Moderate oversized seams with the correct material FAMILY, pitch and finish, not extra strips. '+encode(read(root/'surface_check.json')['fields'])
                task+='\nPreserve the contrast hierarchy of recesses, vents, openings and trim. Match the apparent line weights and highlight intensity, not just item count. Where present, highlight_strokes compares measured luminous lines. Endpoints are full-frame x,y in 0..1000. A line clipped at the border continues outside. Resolve offsets by aligning the actual assembly and hardware; a highlight alone need not be a new emitter. Consider uneven illumination and actual shadow direction, local falloff and contact density.'
                if tuning:
                    task+='\nAlready fitting these broad materials from actual surface measurements. Keep material IDs if editing the same finish. Focus on spatial pattern, construction, gloss, light placement and source geometry: '+encode(tuning)
            if k=='shell' and plan.get('photometry_fit'):
                f=plan['photometry_fit']
                task+='\nAutomatic light meter will refit each area lamp after your changes. Correct source locations, aperture geometry, beam direction, contrast or colors if needed. Power or exposure alone cannot change illumination distribution. '+encode({u:f[u] for u in ('groups','gain','exposure','reference','estimated')})
            if k!='shell':
                task+='\nPrimary and attachment bounds, target vs measured full image 0..1000: '+encode(clearance.projection(sc,self.module(k),plan['camera'],plan['aspect']))
                task+='\nActual world translation beyond initial origin: '+encode(plan['placement_fit']['offsets'].get(k,[0,0]))
            if review.get('registration_retry') and k!='shell':
                task+='\nRegister to matched landmarks before coding. Trace the specific mismatch to a pivot, endpoint or contour, edit those dimensions only.'
            if self.adjustments['view:'+k]:
                task+='\nRepeated failure after prior edits. Change underlying geometry or shading approach. Avoid superficial dimension or brightness tweaks.'
            self.adjustments['view:'+k]+=1
            if k in moved:task+='\nController already adjusting world translation or yaw. Match structure in local coordinates.'
            if k in physical:
                task+='\nSimultaneous physics failure in the SAME revision. Address both in one edit. '+physical[k]
            if k=='shell':
                pairs=[('Original photo',self.photo,1740),('Rejected Cycles view',root/'reference.png',1530)]
                if (root/'surface_pairs.png').exists():
                    pairs.append(('Matched large surfaces, left original and right rendered',root/'surface_pairs.png',880))
            else:
                m=self.module(k)
                projection=clearance.projection(sc,m,sc['camera'],sc['aspect'])
                pairs=list(joint_views) if k in active_pair else matched_repair(self.photo,root,k,m['box'],projection['primary']['actual'])
                from .local_details import owner_detail
                from .source_details import owner_images
                pairs.extend(owner_images(self.job.root/'analysis/closeups',k))
                observed=owner_detail(root,k,pairs)
                if observed:
                    task+='\nAdditional paired inspection region. Visible projection counts only frontmost geometry. Verify the actual photo, scale, occlusion and adjoining details. Restore a missing contour by correcting its real shape or support. Retain valid occlusions; do not invent a part just to fill a rectangle. '+encode(observed)
                locations=clearance.projected_parts(sc,m,plan['camera'],plan['aspect'])
                if locations:
                    task+='\nBranch projections, FULL frame 0..1000 [xmin,ymin,xmax,ymax,ax,ay,bx,by]. A-to-B is its measured principal direction incl hidden parts. Match actual fold, tilt and endpoints seen on the source, preserving every occluded continuation and mount. '+encode(locations)
                if any(b.get('padded_contact') or any(s.get('t')=='soft' for s in b['vis']) for b in sc['bodies'] if b['module']==k):
                    task+='\nPreserve full supported width and spacing; use asymmetry, weighted settling, edge compression, relief and uneven stitching where visible. Match visible overlapping contours with clean physical clearance. The solver fits padded contact layers from real triangulated geometry.'
                opened=any(f.get('remedy')=='opened' or f.get('severity')=='critical' for f in rows)
                if (opened or m.get('structures')) and (root/'inspection.png').exists():
                    pairs.append(('Isolated opened / orbit inspection, neutral light',root/'inspection.png',1260))
                task+='\nCompare actual silhouette, size and orientation of each subpart in the two registered images. Retain unmentioned parts and contacts. A target box usually describes the object itself. A thin lead/trailing accessory may extend beyond it.'
            if router and k not in active_pair and k not in changed_plans and k not in physical:
                if router.numeric(k,rows,pairs):return
            if k in active_pair and k not in physical and all(r.get('joint') or r.get('remedy')=='placement' for r in rows):
                self.patch(k,task,pairs,full=True,allow_repack=True)
            else:self.patch(k,task,pairs,full=True)
        if plan.get('actions_frozen',False) and not requests and not moved and not review['palette_edits'] and not review['change_camera'] and abs(plan['exposure']-old)<.001:
            requests['shell'].append(dict(severity='major',evidence=review['summary'],fix='Improve the lowest-scoring visible architectural or lighting discrepancy. '+encode(review['scores'])))
        applied={b['module'] for b in sc['bodies'] if any(
                  s.get('mat')==patch['material'] and patch['material'] in plan['finishes']
                  for s in b['vis'] for patch in review['palette_edits'])}
        def area(k):
            if k=='shell':return 1.
            x,y,u,v=self.module(k)['box']
            return max(0.,u-x)*max(0.,v-y)/1e6
        # A rejected child leaves the parent available for another correction.
        # Remember which owners have already been tried on this exact image.
        history='from:'+root.name+':'
        tried={k for k in requests if self.adjustments[history+k]}
        prominence={k:area(k) for k in requests}
        send_moved=moved;send_applied=applied
        if router:
            router.visual(requests,moved,applied,tuning,plan['exposure']-old)
            done={k for k,d in router.routes.items() if d['level']==1}
            requests={k:rows for k,rows in requests.items() if k not in done}
            send_moved=moved-set(requests)
            send_applied=applied-set(requests)
        tasks,direct,waiting=dispatch_edits(requests,send_moved,send_applied,self.adjustments,final,review.get('below_target'),
                                           attempted=tried,prominence=prominence,joint=related)
        chosen=list(tasks)
        if router:
            for k in waiting:
                if k in router.routes:router.routes[k]['deferred']=True
        active_pair=related if set(related)<=set(chosen) else ()
        changed_plans=set(chosen)&set(redesign)
        for k in sorted(changed_plans):
            m=self.module(k)
            self.job.event('plan.revised',revision=root.name,module=k,prior=m['size'],
                     proposed=redesign[k]['size'],interpretations=redesign[k]['interpretations'])
            m.update(redesign[k])
        joint_views=[]
        if active_pair:
            a,b=active_pair
            self.adjustments['joint:'+coordination.key(link)]+=1
            plan['joint_fit']=dict(owner=a,neighbor=b)
            boxes=[self.module(k)['box'] for k in active_pair]
            for k in active_pair:
                projection=clearance.projection(sc,self.module(k),sc['camera'],sc['aspect'])
                boxes.extend(r['actual'] for r in projection.values() if r['actual'])
            bounds=np.r_[np.min(boxes,axis=0)[:2],np.max(boxes,axis=0)[2:]]
            joint_views=matched_repair(self.photo,root,'joint_'+a+'_'+b,bounds,bounds.tolist())
            self.job.event('placement.coordinated',revision=root.name,**link)
        else:
            for k in related:
                if k in tasks:tasks[k]=[r for r in tasks[k] if not r.get('joint')]
        for k in chosen:self.adjustments[history+k]+=1
        for k in physical:tasks.setdefault(k,[])
        if physical:self.job.event('repair.coordinated',physical=sorted(physical),combined=sorted(set(physical)&set(requests)&set(tasks)))
        self.parallel(retouch,sorted(tasks.items(),key=lambda row:(row[0] not in physical,not row[1])))
        if actions_frozen:
            self.feedback.assigned(root,set(tasks)|moved|applied)
        self.job.event('vision.rework',revision=root.name,exposure=plan['exposure'],camera=review['change_camera'],
                       programs=chosen,already_tried=sorted(tried),routed=direct,unselected=waiting,moves=sorted(moved),changed_materials=len(review['palette_edits']),tone=tones)
