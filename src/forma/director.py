"""Open-vocabulary photograph survey, contract and metric placement."""
import numpy as np,re
from .brain import obj,vec,enum,TEXT,array,NUM,BOOL,INT
from .common import require,dump,encode,sha
from .planning import crop,CAM,AXES,check_plan
from .optics import guide
from . import fitting
from .object_types import ObjectType, RECOGNITION, plan_object_types

ROOT_ITEM=obj(name=TEXT,physical_type=enum(*ObjectType))
GROUP=obj(id=TEXT,title=TEXT,box=vec(4),nominal=vec(),evidence=TEXT,
          loose=array(ROOT_ITEM,0,72),installed=array(ROOT_ITEM,0,12),
          hinges=INT,slides=INT,strokes=INT,motion=TEXT)
ENCLOSURE=obj(classification=enum('indoor','open','uncertain'),evidence=TEXT,
              apertures=array(obj(side=enum('left','right','front','back','ceiling'),uv=vec(4),evidence=TEXT),0,10),
              finishes=obj(floor=TEXT,walls=TEXT,ceiling=TEXT,illumination=TEXT))
INDEX=obj(room=vec(),camera=CAM,description=TEXT,lighting=TEXT,enclosure=ENCLOSURE,
          groups=array(GROUP,1,22),open_plenum_m=NUM,
          boundary=array(obj(xyz=vec(),pixel=vec(2)),0,6),unknowns=array(TEXT,0,6))
BODY=obj(id=TEXT,wall=enum('left','right','back','front','free'),gap=NUM,
         ground=BOOL,center=vec(),size=vec(),yaw=NUM,box=vec(4),profile=enum('solid','irregular'),
         surface=enum('none','rectangle','circle'),surface_box=vec(4),
         divider=enum('none','left','right','front','back'),
         anchors=array(obj(at=vec(),pixel=vec(2)),0,4),
         primary=array(TEXT,1,16),details=array(obj(name=TEXT,box=vec(4)),0,5))
PLACE=obj(room=vec(),camera_xyz=vec(),objects=array(BODY,1,24),notes=TEXT)
CHECK=obj(edits=array(obj(id=TEXT,yaw=NUM,box=vec(4),reason=TEXT),0,16),
          missed=array(GROUP,0,6),studies=array(obj(id=TEXT,shape=TEXT),0,4),notes=TEXT)
CANON="""When a picture faces the rear wall head-on, use the central wall as back, yaw near 0. In a two-wall oblique view use their visible vertical turn as back LEFT (0,D), with X=0 wall extending to image left and Y=D wall extending to image right. Camera faces -X,+Y. Y=0 behind lens. Estimate camera and subject sizes using perspective and familiar scales. All screen boxes and every pixel field, including boundary points and anchors, use full-photo coordinates from 0 to 1000 on each axis. The image centre is [500,500]. Keep unit 3D coordinates and aperture UV fractions separate. Use short English identifiers and concise English notes."""
ENVELOPE="""Classify the spatial evidence. Choose indoor for a room bounded by architectural walls, flooring and overhead structure, even with an open plenum, a visible doorway or missing sides outside the frame. Use open for genuinely outdoor or semi-open surroundings, uncertain if ambiguous. Do NOT infer an opening from the camera or a cropped boundary. List ONLY confirmed architectural through-openings or glazed bays as apertures. uv = local wall fractions [u0,z0,u1,z1] from 0..1 (not pixels), u increases with world X on front/back or world Y on left/right, heights from floor. Ceiling uses x,y fractions. No aperture behind furniture. Describe the dominant finishes separately with fine vs coarse grain, hue, gloss, pattern spacing, direction, actual seams vs shadows, light source size and bounce. Record overhead layers and suspension independently. Use concise English."""
INVENTORY="""Inspect this photo as production lead. Inspect every image edge and support surface for small or partly occluded objects. Separate adjacent equipment that can be moved independently. Unrestricted object inventory. Nothing has to fit a predefined type. Divide into one group per separately located subject, including at both cropped edges. Each will have its own newly programmed geometry. Keep ALL loose items on a support WITH it (e.g. rug + its table + everything on it), and supported appliances or props with their host. Split objects at a corner. Separate repeated subjects even when they look similar. Normally 6-15 groups. Shell is automatic assignment to a dedicated author: describe room finishes, openings, glazing, ceiling, lighting and permanent trims in description + lighting, NOT a group. Wall art, substantial moving window treatments and freestanding fixtures need groups. Do not add invisible objects. Give each independent graspable article its own root. Check for separate instruments and articles on shelves, narrow items on the floor, detachable soft supports, concealed but necessary access on the far sides of partly visible furniture, and the trace of each end of branching machines. Do not turn unbolted standing furniture into a wall fixture just because it is aligned with a wall. Hardware tied onto a moving part must move with that part; do not ask a loose body to hang unsupported. Group spanning tracks with all their leaves and fittings when their opening motions share space. In 'boundary' give reliable visible room corners only, xyz is 0 or 1 FRACTIONS; if an open plenum, use wall tops as upper corners and record height above them.
Each group: short id; title; tight box and nominal real local width,depth,height of MAIN footprint and silhouette only (exclude supported accessories above AND thin layers such as rugs underneath, include headboards and uprights, account for cropped/occluded geometry); evidence on distinctive forms, panels, colors, attachment and small details. Enumerate EVERY physically separate resting root in 'loose' as a unique short meaningful English name e.g. not just the support but individual pillows, devices, small loose items. 'installed' lists truly fixed bodies only (bolted, built-in or hung). Do NOT put child mechanisms in these lists. List just the fixed mounting hardware as installed for sliding or swinging fixtures, never a fixed copy of the moving part. Give ALL identifiable motion types and realistic minimum hinge, slide and full-stroke counts PER GROUP, including child parts on free equipment: doors, drawers, adjustment, switches, handles that move, axles, forks, joints of equipment. Account for each joint in multi-axis mechanisms, lifters, grippers, tilt and control levers and discrete buttons. For caster-supported furniture account for each fork's swivel plus each of its horizontal rollers (often two per fork), platform yaw, height adjustment, tilt and operable levers. Keep active full travel for every operating leaf/drawer/adjuster/button; continuous rotations, articulated machinery and passive wheels are response motions. strokes <= hinges+slides. Infer hidden counterpart mechanisms conservatively. Preserve all real interactions, do not count imaginary ones. Concise motion breakdown per group. Distinct identifiers ASCII [a-zA-Z][a-zA-Z0-9]* up to 12 characters. No long prose."""
LAYOUT="""Independently place every supplied group in 3D. Estimate actual size and ground contact constrained by perspective, wall locations, support, aisle clearance. Each box and size describes the same MAIN body, excluding smaller items above. For layers on a wider thin rug, measure the table and give rug extents in notes. Use profile irregular for sparse objects (box corners empty). A cropped foreground subject must intersect the visible camera cone. Distinguish an object actually in front of the eye from the physical wall behind the eye. Measure the edge fragment only. Distinguish a unit with its working face hidden from a solid side panel. Center is footprint center at base elevation, ground=true at Z=0, false only for a wall-hung or ceiling assembly. For a product parallel to wall behind it use wall name (left +90, back 0, right -90), estimate rear gap to wall in m (few mm if mounted). For other objects use free. Object yaw rotates local -Y (working front, seat knees, opening side or foot of a bed) to face out, NOT camera yaw. Compare backs and feet. Camera Y small positive. Distinguish the outer room from a nearer partition. Where the view continues past a divider, keep foreground and background at their different depths. Set divider to the local wall side behind the foreground object, wall=free, and use divider=none everywhere else. For a clearly visible horizontal top spanning the main body at full height, set surface=circle for a true circular rim, rectangle for rectangular tops. Measure surface_box as the tight bounding box of that upper face alone, including both far and near edges, ignoring items on it and excluding the vertical apron and legs. Keep diameter equal along both local horizontal axes for a circle. For clipped, uncertain or nonplanar tops, use surface=none and [0,0,0,0]. Measure anchors on the actual surface or feet, never on an empty bounding-box corner. Give up to 3 most reliable landmark correspondences per rigid subject. at is LOCAL FRACTIONS within its oriented box, x in [-.5,.5] left to right, y [-.5,.5] front to rear, z [0,1] bottom to top. pixel is [x,y] normalized to full image 0..1000. No uncertain anchors. State primary, an array of exact body names forming that main silhouette including back supports, omitting overlaid smaller additions and underlying rugs. Correct any conflated survey sizes. Also measure 'details' boxes for secondary bodies above, below or beside the main body, using exact body names and the whole-photo coordinate system. Measure front floor contacts and tabletop corners especially near foreground. Give short English notes."""

def identifier(s,fallback,used):
    key=re.sub('[^A-Za-z0-9]','',s)[:12]
    if not key or not key[0].isalpha():key=fallback
    name=key;i=1
    while name.lower() in used:
        i+=1;name=key+str(i)
    used.add(name.lower())
    return name

def normalize(groups,used):
    result=[]
    for entry in groups:
        k=identifier(entry['id'],'part',used)
        roots=set()
        physical_types={}
        def register(item,fallback):
            # Old inventories contain names only. Keep their normalized identifiers.
            if isinstance(item,str):return identifier(item,fallback,roots)
            name=identifier(item['name'],fallback,roots)
            physical_types[name]=item['physical_type']
            return name
        loose=[register(x,'item') for x in entry['loose']]
        mounted=[register(x,'fixture') for x in entry['installed']]
        if not loose and not mounted:loose.append(k)
        h,s=[max(0,int(entry[x])) for x in ('hinges','slides')]
        require(h+s<=55 and 0<=entry['strokes']<=h+s,'invalid motion inventory '+k)
        result.append(dict(id=k,title=entry['title'],priority='key',evidence=entry['evidence'],
            box=fitting.box_clip(entry['box']),nominal=np.clip(entry['nominal'],.023,15).tolist(),
            motion=entry['motion'],physical_types=physical_types,loose=loose,installed=mounted,min_hinges=h,min_slides=s,
            min_strokes=entry['strokes'],min_free=len(loose)))
    return result

def layout_contract(ids):
    require(len(ids)>0 and len(ids)==len(set(ids)),'unique placement IDs required')
    body=obj(**dict(BODY['properties'],id=enum(*ids)))
    return obj(**dict(PLACE['properties'],objects=array(body,len(ids),len(ids))))

def make_module(o,rec):
    wall=rec['wall'];yaw=fitting.WALLS.get(wall,rec['yaw'])
    size=np.clip(rec['size'],np.array(o['nominal'])*.35,np.array(o['nominal'])*1.92)
    names=o['loose']+o['installed']
    primary=[k for k in rec.get('primary',[]) if k in names] or names
    details={e['name']:fitting.box_clip(e['box']) for e in rec.get('details',[]) if e['name'] in names}
    prior=np.clip(o['nominal'],size*.78,size*1.24)
    ground=bool(rec['ground'])
    gap=float(np.clip(rec['gap'],.018 if ground else .001,.58 if ground else .08))
    org=list(rec['center'])
    if ground:org[2]=0.
    mode=('mixed' if o['loose'] else 'installed') if o['installed'] else 'movable'
    o=dict(o)
    plane=fitting.surface(rec)
    if plane:o['surface']=plane
    if ground and rec.get('divider') in fitting.WALLS:
        o['divider_side']=rec['divider']
        wall='free'
        yaw=rec['yaw']
    return dict(o,nominal=prior.tolist(),primary=primary,details=details,mode=mode,origin=org,size=size.tolist(),yaw_deg=round(float(yaw),4),wall=wall,
                wall_gap=gap,ground=ground,objects=[o['id']],anchors=fitting.image_marks(rec['anchors']),
                box=fitting.box_clip(rec['box']),profile=rec['profile'],materials=[],open_program=True)

V08_CHECK=obj(**CHECK['properties'],
    bindings=array(obj(id=TEXT,kind=enum('opening','mounted','against','independent'),
                       side=enum('left','right','front','back','free'),face=TEXT,host=TEXT),0,24),
    series=array(obj(id=TEXT,stem=TEXT,count=INT,members=array(TEXT,0,96),layout=TEXT),0,8))

def plan_scene(brain,photo,info):
    from . import spatial
    job=brain.job
    analysis=job.root/'analysis';analysis.mkdir(exist_ok=True)
    aspect=info['size'][0]/info['size'][1]
    cv=fitting.directions(photo,info)
    dump(analysis/'lines.json',cv)
    optics=dict(exif=info['hfov_35mm'],manhattan=cv['camera'] if fitting.reliable(cv) else 'focal length ambiguous; infer from visible proportions')
    if not fitting.reliable(cv) and cv.get('axis_support',[0,0,0])[2]>=10:
        optics['vertical_roll_deg']=cv['camera']['roll_deg']
    pic=('Source image',photo,2030)
    from . import interaction
    freeze_actions=getattr(job,'freeze_actions',False)
    rules=interaction.inventory(INVENTORY,job) if freeze_actions else INVENTORY
    rules+='\n'+RECOGNITION
    text='\n'.join([AXES,CANON,ENVELOPE,rules,encode(optics)])
    if freeze_actions:text+=spatial.SURVEY
    text+=' Use outer room corners only for boundary points. Distinguish foreground partitions from outer walls in connected spaces. Estimate eye height from the foreshortening of horizontal surfaces and the visible amount of their tops.'
    overview=brain.ask('survey',text,[pic],INDEX,effort='medium',tokens=7100)
    dump(analysis/'survey_raw.json',overview)
    used={'shell'}
    objects=normalize(overview['groups'],used)
    cam=fitting.align(overview['camera'],cv,info['hfov_35mm'])
    size=np.clip(overview['room'],[2.,2.,2.2],[17.,17.,6.4]).tolist()
    grid=analysis/'grid.png'
    guide(photo,cam,size,grid)
    def placement(label,required,prior=()):
        subjects=[{k:o[k] for k in ('id','title','box','nominal','evidence','loose','installed')} for o in required]
        task='\n'.join([AXES,CANON,LAYOUT,'Room and camera estimates '+encode([size,cam]),
            'Place exactly these groups by id '+encode(subjects)])
        if freeze_actions:task+=spatial.LAYOUT
        if prior:task+='\nExisting groups, context only: '+encode(prior)
        schema=PLACE
        if getattr(job,'v08',False):
            ids=[o['id']for o in required]
            schema=layout_contract(ids)
            task+='\nReturn one full placement per listed ID in that order. No duplicates. Exact count '+str(len(ids))+': '+encode(ids)
        return brain.ask(label,task,[pic,('Estimated 0.5m grid',grid,1200)],schema,
                         effort='medium',tokens=7100 if len(required)>5 else 3500)
    block=placement('layout',objects)
    dump(analysis/'layout_raw.json',block)
    index={m['id']:m for m in block['objects']}
    room=np.clip(block['room'],[2.,2.,2.2],[17.,17.,6.4]).tolist()
    pos=np.clip(block['camera_xyz'],[.12,.10,.65],[room[0]-.1,2.25,2.35]).tolist()
    shell=dict(id='shell',box=[0,0,1000,1000],title='Architecture, openings, lighting and fixed surfaces',evidence=overview['description'],
               origin=[0.,0.,0.],yaw_deg=0.,size=room,wall='free',objects=[],mode='shell',materials=[],
               min_hinges=0,min_free=0,min_slides=0,min_strokes=0,loose=[],installed=[],open_program=True)
    base=dict(room=room,enclosure=overview['enclosure'],aspect=aspect,camera={**cam,'p':pos},lens_prior=cam,views=[],layout_rationale=block['notes'],
           recess=min(.9,max(0.,overview['open_plenum_m'])),boundary=[p for p in fitting.image_marks(overview['boundary'])
                   if all(t in (0,1) for t in p['xyz']) and 0<=min(p['pixel']) and max(p['pixel'])<=1000],
           approximations=[*overview['unknowns'],'Hidden surfaces, dimensions, mass and mechanical properties are estimated from a single image.'],
           palette=[],modules=[shell],exposure=0.,rtx_factor=118.,method='object_programs_v1')
    if overview['enclosure']['classification']=='indoor':
        base['approximations'].append('Room boundaries outside the frame follow the fitted outline and nearby visible materials. Only openings supported by the image are retained.')
    if base['boundary']!=overview['boundary']:
        job.event('survey.landmarks',raw=overview['boundary'],screen=base['boundary'])
    def append(subjects):
        missing=[o for o in subjects if o['id'] not in index]
        if missing:
            supplement=placement('place_missing',missing,[{k:x[k] for k in ('id','center','size')} for x in index.values()])
            index.update({k['id']:k for k in supplement['objects']})
        for o in subjects:
            require(o['id'] in index,'missing placement '+o['id'])
            m=make_module(o,index[o['id']])
            # A sparse silhouette does not fill a rectangular volume. Retain the
            # source aspect estimate through both fits, still allowing rescaling.
            if freeze_actions and m['profile']=='irregular':m['size_prior']=list(m['size'])
            base['modules'].append(m)
    append(objects)
    fit=fitting.layout(base,cv,aspect)
    dump(analysis/'fit.json',fit)
    guide(photo,base['camera'],base['room'],analysis/'projection.png',base['modules'][1:])
    prompt=AXES+'\n'+CANON+"""
Review photo coverage independently. Are any substantial objects NOT assigned? Return missed groups only if absent, never duplicate a supported item or architecture. Correct yaw of free standing objects (e.g. front vs back from feet/seat, depth axis) and tight photo boxes in absolute normalized coordinates where needed. Box refers to the main body excluding raised accessories. Ignore empty box corners on irregular objects. Use only assigned IDs for edits. Use 'studies' to examine 2-4 of the most visually distinctive or hard to construct assigned subjects on the source. Read the ORIGINAL pixels closely; do not describe the annotation. For each give a short technical modeling brief in English, up to ~120 characters. Inspect bilateral, folded, branching and partially occluded structures first. Count distinct proximal mounts and distal endpoints, distinguishing parallel limbs vs a single folded member. Follow both sides in depth, infer physically necessary hidden continuations and label uncertain ones. Trace its contour and thickness, break down compound geometry with positions, relative sizes, poses, direction of facing and occlusion. Include fine defining details: casings vs exposed joints, free endpoints and continuous paths on machinery, tension creases, edge thickness and asymmetry on fabric, reflectance, highlights and transmission on glazing. Only observed details relevant to that specific subject. Avoid generic prose. For new groups use the same independent inventory rules:
"""+rules+'\nExisting subjects '+encode([{k:m[k] for k in ('id','title','box','yaw_deg','wall','loose','installed')}
                         for m in base['modules'][1:]])
    if getattr(job,'v08',False):prompt+=spatial.REVIEW
    rev=brain.ask('projection_review',prompt,[pic,('Fitted wireframes',analysis/'projection.png',1400)],V08_CHECK if getattr(job,'v08',False) else CHECK,
                  effort='medium',tokens=5400 if freeze_actions else 3550)
    dump(analysis/'projection_review.json',rev)
    for m in base['modules'][1:]:
        change=next((p for p in rev['edits'] if p['id']==m['id']),None)
        if not change:continue
        box=fitting.box_clip(change['box'])
        if max(abs(np.subtract(box,m['box'])))<145:m['box']=box
        if m['wall']=='free':m['yaw_deg']=change['yaw']
    new=normalize(rev['missed'],used)
    if new:
        append(new)
        objects.extend(new)
    for m in base['modules']:
        study=next((p['shape'] for p in rev['studies'] if p['id']==m['id']),None)
        if study:m['shape_study']=study[:650]
    survey=dict(observations=objects,description=overview['description'],lighting=overview['lighting'])
    if freeze_actions:
        if getattr(job,'v08',False):spatial.interpret(base,rev)
        interaction.freeze(brain,photo,base,survey,analysis)
    if freeze_actions:
        from .source_details import prepare
        prepare(photo,base['modules'][1:],analysis/'closeups')
    for m in base['modules'][1:]:
        m['object_types']=plan_object_types(m)
        m.pop('physical_types',None)
        observation=next(o for o in objects if o['id']==m['id'])
        observation['physical_types']={n:r['physical_type'] for n,r in m['object_types'].items()}
    dump(analysis/'survey.json',survey)
    dump(analysis/'fit_final.json',fitting.layout(base,cv,aspect,final=True))
    if overview['enclosure']['classification']=='indoor':
        base['camera']['p']=np.clip(base['camera']['p'],.12,np.array(base['room'])-.12).round(6).tolist()
    if freeze_actions:spatial.bind(base)
    fitting.rig(base)
    guide(photo,base['camera'],base['room'],analysis/'fitted.png',base['modules'][1:])
    if getattr(job,'v08',False):base['v08']=True
    check_plan(base,survey)
    for m in base['modules']:
        rects=np.asarray([m['box'],*m.get('details',{}).values()])
        combined=[*rects.min(0)[:2],*rects.max(0)[2:]]
        crop(photo,analysis/'crops'/(m['id']+'.png'),combined,.155)
    dump(analysis/'contract.json',base)
    job.event('plan.committed',sha256=sha(analysis/'contract.json'),modules=len(base['modules']),
              architecture=base['method'],camera=base['camera'],added=len(new),roots=sum(m['min_free'] for m in base['modules']),
              joints=sum(m['min_hinges']+m['min_slides'] for m in base['modules']))
    return survey,base

def photometry(photo,root):
    """Matched tonal statistics on non-clipped areas, without baking photo pixels."""
    from PIL import Image
    def samples(path):
        with Image.open(path) as pic:return np.asarray(pic.convert('RGB').resize((360,260)),float)
    source=samples(photo);render=samples(root/'reference.png')
    y=source.mean(-1);z=render.mean(-1)
    mid=(y>72)&(z>64)&(z<247)&(y<247)&(np.abs(y-z)<101)
    gain=0.
    if mid.mean()>.14:
        gain=float(np.clip(np.median(np.log2((y[mid]+8)/(z[mid]+8)))*3.38,-1.35,1.35))
    def describe(v):return np.percentile(v,[5,25,50,75,95]).round(1).tolist()
    result=dict(source=describe(y),candidate=describe(z),matched=float(mid.mean()),exposure_delta_ev=gain)
    dump(root/'tonality.json',result)
    return result
