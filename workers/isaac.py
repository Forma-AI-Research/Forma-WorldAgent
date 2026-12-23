"""Isolated RTX test runner. The stage is always read from an extracted archive.
Never runs model-authored code, never changes a persistent layer or sets any pose.
"""
from pathlib import Path
import sys,os,time,math,json,traceback,hashlib
from collections import defaultdict
BASE=Path(os.environ['FORMA_TEST_ROOT']).resolve()
OUT=BASE/'observations';OUT.mkdir(exist_ok=True)
USD=BASE/'scene.usd'
cfg=json.loads((BASE/'test.json').read_text('utf8'))
scene=json.loads((BASE/'scene.json').read_text('utf8'))
MODE=cfg['mode']
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(name,data):
    (OUT/name).write_text(json.dumps(data,indent=2,allow_nan=False,ensure_ascii=False,
               default=lambda t:t.tolist() if hasattr(t,'tolist') else str(t)),encoding='utf8')
def log(*s):print('FORMA_TEST',*s,flush=True)
def need(cond,msg):
    if not cond:raise RuntimeError(msg)
need(digest(USD)==cfg['sha256'],'bad USD digest')
KITROOT=Path(__file__).resolve().parent/'kit-state';KITROOT.mkdir(exist_ok=True)
from isaacsim import SimulationApp
gpu_index=int(os.getenv('FORMA_ACTIVE_GPU','0'))
app=SimulationApp(dict(active_gpu=gpu_index,physics_gpu=gpu_index,headless=True,width=512,height=384,renderer='RaytracedLighting',multi_gpu=False,
    enable_crashreporter=False,extra_args=['--portable','--portable-root',KITROOT.as_posix(),'--/app/asyncRendering=false','--/app/fastShutdown=true',
    '--/physics/updateToUsd=true','--/crashreporter/enabled=false','--/crashreporter/uploadDumps=false',
    '--/app/file/ignoreUnsavedOnExit=true','--/app/metrics/enabled=false','--/app/enableTelemetry=false']))
import numpy as np
import carb,omni.usd,omni.timeline,omni.physx
from pxr import Usd,UsdGeom,UsdPhysics,UsdUtils,PhysxSchema,PhysicsSchemaTools,Sdf
from omni.physx.bindings._physx import PhysicsInteractionEvent as Event
phy=omni.physx.get_physx_interface()
sim=omni.physx.get_physx_simulation_interface()
query=omni.physx.get_physx_scene_query_interface()
items={b['id']:b for b in scene['bodies']}
moving={k:b for k,b in items.items() if b['mass']>0.}
links={k:b['joint'] for k,b in moving.items() if b['joint']}
roots=[k for k,b in moving.items() if not b['joint']]
keys=list(moving)
path=lambda k:'/World/Objects/'+k
poses0={k:(np.asarray(b['p'],float),np.asarray(b['R'],float)) for k,b in items.items()}
def norm(v):return v/max(np.linalg.norm(v),1e-12)
def vec(x):return carb.Float3(*map(float,x))
def rot(q):
    x,y,z,w=q
    return np.array([[1-2*y*y-2*z*z,2*x*y-2*w*z,2*x*z+2*w*y],
                     [2*x*y+2*w*z,1-2*x*x-2*z*z,2*y*z-2*w*x],
                     [2*x*z-2*w*y,2*y*z+2*w*x,1-2*y*y-2*x*x]],float)
def pose7(k):
    r=phy.get_rigidbody_transformation(path(k))
    need(r.get('ret_val'),'no rigid body transform '+k)
    return list(r['position'])+list(r['rotation'])
def pose(k):
    if k not in moving:return poses0[k]
    r=np.array(pose7(k),float)
    return r[:3],rot(r[3:])
def frame_all():return np.asarray([pose7(k) for k in keys],np.float32)
def capture(name,frames):
    f=np.asarray(frames,dtype=np.float32)
    need(f.ndim==3 and f.shape[1:]==(len(keys),7) and np.isfinite(f).all(),'pose trace')
    np.savez_compressed(OUT/(name+'.npz'),names=np.array(keys),pose=f,sha256=cfg['sha256'],hz=120)
def joint(k):
    j=links[k];i=j['parent'];a,A=pose(i);p,Q=pose(k)
    axis=np.asarray(j['axis'])
    if j['type']=='slide':return float((A.T@(p-a)-j['pivot'])@axis)
    rest=poses0[i][1].T@poses0[k][1]
    delta=A.T@Q@rest.T
    ref=norm(np.cross(axis,np.eye(3)[np.argmin(abs(axis))]))
    return math.degrees(math.atan2(float(np.cross(ref,delta@ref)@axis),float(ref@delta@ref)))
def tilt(k):
    z=pose(k)[1][:,2];z0=poses0[k][1][:,2]
    return math.degrees(math.acos(float(np.clip(z@z0,-1,1))))
def span(j):return max((j['low'],j['high']),key=abs)
def drag_limit(k):
    if k not in links:return .002
    j=links[k]
    if j['type']=='hinge':return 1.
    d=abs(span(j))
    return .0003 if d<.010 else .001 if d<.064 else .010
def travel_limit(k):
    j=links[k]
    if j['type']=='hinge':return .85
    return .00024 if abs(span(j))<.010 else .0019
def active(k):return links[k].get('test','stroke')=='stroke'
class World:
    def __init__(self,stagepath):
        self.stage=Usd.Stage.Open(stagepath.as_posix())
        self.stage.SetEditTarget(self.stage.GetSessionLayer())
        self.cache=UsdUtils.StageCache.Get()
        self.sid=self.cache.Insert(self.stage).ToLongInt()
        # Sdf path encodings depend on the lifetime of interned USD path data.
        # The stage and these owning Sdf.Path objects outlive all calls.
        self.paths={k:self.stage.GetPrimAtPath(path(k)).GetPath() for k in keys}
        self.ids={k:PhysicsSchemaTools.sdfPathToInt(p) for k,p in self.paths.items()}
        self.starts=0;self.forces=defaultdict(int)
        self.verify_targets()
        hz=PhysxSchema.PhysxSceneAPI(self.stage.GetPrimAtPath('/World/PhysicsScene')).GetTimeStepsPerSecondAttr().Get()
        need(hz==120,'rate must be 120')
        self.dt=1./hz;self.running=False;self.i=0
    def verify_targets(self):
        need(len(set(self.ids.values()))==len(keys),'ambiguous body identifiers')
        for k,p in self.paths.items():
            need(p==Sdf.Path(path(k)) and self.stage.GetPrimAtPath(p).HasAPI(UsdPhysics.RigidBodyAPI),'bad actor path')
            need(PhysicsSchemaTools.intToSdfPath(self.ids[k])==p and PhysicsSchemaTools.sdfPathToInt(p)==self.ids[k],'stale force target')
    def start(self,settle=0):
        self.stop();self.stage.GetSessionLayer().Clear()
        need(sim.attach_stage(self.sid),'PhysX refused stage')
        self.i=0;self.running=True;self.verify_targets();self.starts+=1
        self.step(settle)
    def stop(self):
        if self.running:sim.detach_stage()
        self.running=False
    def close(self):
        self.stop()
        write('target_binding.json',dict(version=cfg['sha256'],bodies=len(keys),unique=len(set(self.ids.values())),
              verified_starts=self.starts,paths={k:str(p) for k,p in self.paths.items()},force_calls=dict(self.forces)))
        self.cache.Erase(self.stage)
    def step(self,n=1):
        for _ in range(n):
            sim.simulate(self.dt,self.i*self.dt);sim.fetch_results();self.i+=1
    def wake(self,k):
        sim.wake_up(self.sid,self.ids[k])
    def force(self,k,F,p):
        self.wake(k);sim.apply_force_at_pos(self.sid,self.ids[k],vec(F),vec(p),'Force')
        self.forces[k]+=1

def gravity(w,steps):
    w.start()
    all_frames=[]
    for n in range(steps):
        w.step();all_frames.append(frame_all())
    w.stop()
    capture('gravity',all_frames)
    frames=np.asarray(all_frames,dtype=float)
    p0=np.array([poses0[k][0] for k in keys])
    d=np.linalg.norm(frames[:,:,:3]-p0[None],axis=-1)*1000
    worst={}
    for i,k in enumerate(keys):
        qs=frames[:,i,3:];qs=qs/np.linalg.norm(qs,axis=1,keepdims=True)
        initial=poses0[k][1]
        trace=np.einsum('nij,ij->n',np.array([rot(q) for q in qs]),initial)
        r=np.degrees(np.arccos(np.clip((trace-1)*.5,-1,1)))
        worst[k]=dict(mm=float(d[:,i].max()),deg=float(r.max()),mm_step=int(d[:,i].argmax())+1,deg_step=int(r.argmax())+1)
    failed=[k for k,e in worst.items() if e['mm']>=2 or e['deg']>=1]
    row=dict(steps=steps,hz=120,dt=w.dt,bodies=len(keys),peak_mm=float(d.max()),peak_deg=max(v['deg'] for v in worst.values()),
             per_body=worst,failed=failed,passed=not failed)
    log('gravity',steps,row['peak_mm'],row['peak_deg'],failed[:12]);write('gravity.json',row)
    return row

def subtree(k):
    yield k
    for child,link in links.items():
        if link['parent']==k:yield from subtree(child)
def center(b):
    if b.get('com') is not None:return np.array(b['com'],float)
    weights=[np.prod(s['s']) for s in b['shapes']]
    return np.average([s['c'] for s in b['shapes']],axis=0,weights=weights)
def motor(w,k,target,timeout=4.,gain=1.,save=None):
    """PD force or pure force couple; target never written to stage or motor."""
    j=links[k];parent=j['parent'];hinge=j['type']=='hinge';x0=joint(k)
    family=list(subtree(k))
    total=sum(moving[z]['mass'] for z in family)
    mass=moving[k]['mass'];a0=pose(parent)[0]
    axis0=pose(parent)[1]@j['axis']
    needs_torque=hinge and abs(axis0[2])<.99999
    centers={z:center(moving[z]) for z in family}
    payload=total-mass
    resting_gravity=total*9.81*float(axis0[2]) if not hinge else 0.
    if parent in moving:w.wake(parent)
    for z in family:w.wake(z)
    button=not hinge and max(abs(j['low']),abs(j['high']))<.010
    direction=math.copysign(1.,target-x0) if target!=x0 else 0.
    end_stop=target in (j['low'],j['high'])
    bias=direction*max(.012,.25*j['spring']*abs(span(j))) if button and end_stop else 0.
    qlast=x0;tilt_max=shift_max=0.;qmin=qmax=x0;small=0;commands=[]
    shapes=items[k]['shapes'];axes=poses0[k][1].T@poses0[parent][1]@j['axis']
    inertia=0.;volume=0.
    for s in shapes:
        c=np.array(s['c']);d=np.array(s['s']);v=d.prod();volume+=v
        ax=np.array(s['R']).T@axes
        inertia+=v*(np.dot(np.cross(c,axes),np.cross(c,axes))+np.sum(d*d*(1-ax*ax))/12.)
    inertia=max(.000001,mass*inertia/max(1e-12,volume))
    dragging=float(j['damp'])
    wn=10.5*gain if hinge else 12.6*gain
    if hinge and payload>0:
        origin=pose(k)[0]
        for z in family[1:]:
            pp,rr=pose(z);distance=float(np.linalg.norm(np.cross(pp+rr@centers[z]-origin,axis0)))
            inertia+=moving[z]['mass']*distance**2
    M=inertia if hinge else total
    kp=max(wn**2*M,dragging*6.8*gain,1.1*j['spring']*gain)
    kd=max(.14*M,1.83*math.sqrt(kp*M)-dragging)
    cap=max(M*(19. if hinge else 5.5),dragging*(2.75 if hinge else .70),.012 if hinge else .55)*gain
    for i in range(round(timeout*120)):
        raw=joint(k)
        q=qlast+(raw-qlast+180)%360-180 if hinge else raw
        qmin=min(q,qmin);qmax=max(q,qmax)
        dv=(q-qlast)/w.dt;qlast=q
        p,A=pose(parent);a=A@j['axis'];tip,_=pose(k)
        tilt_max=max(tilt_max,tilt(parent));shift_max=max(shift_max,float(np.linalg.norm(p-a0))*1000)
        diff=target-q;coef=math.pi/180 if hinge else 1.
        push=(kp*diff-kd*dv)*coef
        if j['spring']:push+=j['spring']*q*coef
        compensation=0.
        if not hinge:
            compensation=total*9.81*a[2]
        elif needs_torque:
            for z in family:
                cp,cr=pose(z)
                compensation+=float(np.cross(cp+cr@centers[z]-tip,[0.,0.,9.81*moving[z]['mass']])@a)
        # The bounded actuator budget is in addition to the carried load.
        # A tiny end-stop preload models a maintained finger press or release.
        extra=min(abs(j['spring']*q*coef), 10.*cap)
        push=float(np.clip(push+bias,-cap-extra,cap+extra)+compensation)
        if hinge:
            arm=norm(np.cross(a,np.eye(3)[np.argmin(abs(a))]))
            radius=max(.018,min(.38,math.sqrt(inertia/mass)))
            f=np.cross(a,arm)*push/radius
            w.force(k,f,tip+arm*radius);w.force(k,-f,tip)
        else:w.force(k,a*push,tip)
        w.step()
        commands.append([round(float(q),7),round(push,7)])
        if save is not None:save.append(frame_all())
        if abs(diff)<travel_limit(k)*.31 and abs(dv)<(.9 if hinge else .0035):small+=1
        else:small=0
        if small>=11:break
    end=joint(k)
    return dict(start=x0,target=target,end=end,steps=i+1,payload_kg=round(payload,8),moving_mass_kg=round(total,8),
                axial_weight_N=round(resting_gravity,8),end_preload_N=round(bias,8),peak_tilt_deg=tilt_max,peak_shift_mm=shift_max,
                min=qmin,max=qmax,error=abs(end-target),applied='force couple (Nm)' if hinge else 'force (N)',response=commands)
def prepare(w,k):
    w.start(60)
    preceding=[]
    for dep in links.get(k,{}).get('requires',[]):
        a=motor(w,dep,span(links[dep]))
        preceding.append(dict(key=dep,end=a['end'],error=a['error']))
        need(a['error']<travel_limit(dep),'blocked prerequisite '+dep)
    return preceding
def travel(w,k,gain=1.,record=None):
    prior=prepare(w,k)
    rows=[]
    j=links[k];tol=travel_limit(k)
    for target in (j['low'],j['high']):
        if abs(target)<1e-7:continue
        a=motor(w,k,target,5.,gain,record)
        w.step(7)
        b=motor(w,k,0.,5.,gain,record)
        ok=max(a['error'],b['error'])<tol and max(a['peak_tilt_deg'],b['peak_tilt_deg'])<1.
        rows.append(dict(outbound=a,returning=b,passed=ok))
    w.stop()
    return dict(gain=gain,tests=rows,unit='deg' if j['type']=='hinge' else 'm',preconditions=prior,tolerance=tol,
                passed=bool(rows and all(r['passed'] for r in rows)))

def face_probes(shapes,p,A,*,rim=False):
    """Additional visible-surface candidates for broad bodies in a stack.
    Centre rays often exit a thin object through a neighbouring support.
    Every probe still needs a closest-hit PhysX query and native pickup.
    """
    for s in sorted(shapes,key=lambda s:-np.prod(s['s']))[:10]:
        d=np.array(s['s'])*.5
        U=A@s['R'];center=p+A@s['c']
        for axis in range(3):
            tangent=max((q for q in range(3) if q!=axis),key=lambda q:d[q])
            for sign in (1.,-1.):
                normal=sign*U[:,axis]
                # Preserve centre-first probes. If their rays were occluded,
                # scan the short in-plane direction as well. A thin visible
                # band can run along a long face under an overhanging article.
                across=3-axis-tangent
                for offset in (0.,-.65,.65):
                    point=center+d[axis]*normal+offset*d[tangent]*U[:,tangent]
                    if rim:
                        for t in (-.78,.78,-.91,.91):
                            yield point+t*d[across]*U[:,across],normal
                    else:yield point,normal

def aimed(k,trial=0):
    # Try exposed faces at successive viewing distances. A ray starting inside its
    # target is rejected. Spread lever arms for small knobs and caster wheels.
    p,A=pose(k)
    j=links.get(k)
    if j:
        axis=pose(j['parent'])[1]@j['axis'];hinge=j['type']=='hinge'
        sign=math.copysign(1.,span(j))
    else:axis=None;hinge=False
    views=[(0,-1,.25),(.75,-1,.37),(-.83,-1,.14),(0,1,.2),(1,0,.23),(-1,0,.04),(0,0,1),
           (-1,1,.4),(1,1,.3),(.3,-1,1),(-.31,.75,1),(0,0,-1)]
    sh=items[k]['shapes'];targets=[]
    for s in sh:
        d=np.array(s['s']);a=A@s['R'];c=p+A@s['c']
        targets.append((c,d))
        if hinge:
            for i in range(3):
                for u in (-.40,.40):targets.append((c+a[:,i]*u*d[i],d))
    if hinge:targets.sort(key=lambda pair:-np.linalg.norm(np.cross(axis,pair[0]-p)))
    elif j:targets.sort(key=lambda pair:float((p-pair[0])@axis)*sign)
    else:targets.sort(key=lambda pair:-float(pair[1].prod()))
    dist_list=[1.15,.72,.46,.26,.12,.065,.033,.017,.009,.004]
    best=None;best_score=-1.
    for dist in dist_list:
        hits=0
        for target,dims in targets[:(10 if hinge else 6)]:
            for ix,eye in enumerate(views):
                view=A@norm(np.array(eye,float))
                origin=target+view*dist
                ray=vec(-view)
                hit=query.raycast_closest(vec(origin),ray,dist+.15)
                if hit.get('rigidBody','')!=path(k) or hit['distance']<.001:continue
                if not phy.is_interactive_actor_raycast(vec(origin),ray):continue
                grasp=np.asarray(hit['position'],float)
                if j:
                    lever=np.cross(axis,grasp-p) if hinge else axis
                    length=np.linalg.norm(lever)
                    if length<.001:continue
                    delta=norm(lever)*sign
                else:
                    length=1
                    delta=norm(np.array([.48*(-1 if trial%2 else 1),-.54,.86]) if trial<2 else np.array([.15,.28,1.]))
                align=abs(float(delta@view))
                score=(1.-align**2)*min(1.,float(hit['distance'])/.27)*min(.6,length)
                if trial:score*=.7+.3*abs(float(np.sin((ix+1)*1.8+trial*2.65)))
                if score>best_score:
                    best_score=score
                    best=(origin,hit,grasp,delta,int(ix),dist)
                hits+=1
        if hits and best_score>.003:break
    if best is None and not j:
        for rim,gap in ((rim,gap) for rim in (False,True) for gap in (.48,.23,.09,.04)):
            for i,(surface,normal) in enumerate(face_probes(sh,p,A,rim=rim)):
                eye=surface+normal*gap
                ray=vec(-normal)
                hit=query.raycast_closest(vec(eye),ray,gap+.03)
                if hit.get('rigidBody','')!=path(k) or hit['distance']<.001:continue
                if not phy.is_interactive_actor_raycast(vec(eye),ray):continue
                delta=norm(np.array([.48*(-1 if trial%2 else 1),-.54,.86]) if trial<2 else np.array([.15,.28,1.]))
                score=1.-float(delta@normal)**2
                if score>best_score:
                    best=(eye,hit,np.asarray(hit['position'],float),delta,i+len(views),gap)
                    best_score=score
            if best is not None:break
    return best

def grab(w,k,power=1.,trial=0,record=None,nframes=0):
    prep=prepare(w,k);settings=carb.settings.get_settings()
    settings.set_float('/physics/pickingForce',power)
    row=dict(passed=False,preconditions=prep,force_coefficient=power,threshold=drag_limit(k),raycast=None,
             unit='deg' if k in links and links[k]['type']=='hinge' else 'm')
    best=aimed(k,trial)
    if best:
        origin,hit,point,delta,index,dist=best
        initial=joint(k) if k in links else pose(k)[0]
        change=(.36 if k in links else .40)*[1.,1.45,1.95,2.45][min(trial,3)]*delta
        def ray(a):return vec(norm(point+change*a-origin))
        phy.update_interaction(vec(origin),ray(0.),Event.MOUSE_DRAG_BEGAN)
        w.step(2)
        samples=[]
        for i in range(124):
            alpha=.5-.5*math.cos(math.pi*min(1.,(i+1)/90.))
            phy.update_interaction(vec(origin),ray(alpha),Event.MOUSE_DRAG_CHANGED)
            w.step()
            if record is not None:record.append(frame_all())
            if k in links:
                x=joint(k)-initial
                if links[k]['type']=='hinge':x=(x+180)%360-180
            else:x=float(np.linalg.norm(pose(k)[0]-initial))
            samples.append(round(x,8))
        phy.update_interaction(vec(origin),ray(1.),Event.MOUSE_DRAG_ENDED)
        if record is not None:
            while len(record)<nframes:
                w.step();record.append(frame_all())
        else:w.step(12)
        peak=max(samples,key=abs)
        row.update(raycast=hit['rigidBody'],proxy=hit['collision'],eye=origin.tolist(),grasp=point.tolist(),dist=float(hit['distance']),
                   displacement=change.tolist(),peak=peak,values=samples,passed=abs(peak)>drag_limit(k))
    w.stop()
    return row
def impulses(w,k,trial=0):
    # Independent response test for passive swivels, axles and mechanisms with multiple axes.
    prep=prepare(w,k);j=links[k]
    start=joint(k);trace=[]
    hinge=j['type']=='hinge'
    target=span(j);direction=math.copysign(1.,target)
    mass=moving[k]['mass'];lever=max(max(s['s']) for s in items[k]['shapes'])
    threshold=1. if hinge else min(.004,.25*abs(target))
    caster=any(v.get('type')=='wheel' for c in moving.values() if c['joint'] and c['joint']['parent']==k for v in c['shapes'])
    wheel=any(s.get('type')=='wheel' for s in moving[k]['shapes'])
    root=moving[k]['root']
    root_mass=sum(c['mass'] for c in moving.values() if c['root']==root)
    for i in range(185):
        p,R=pose(k);axis=pose(j['parent'])[1]@j['axis']
        if (caster or wheel) and root in moving:
            # Steer by rolling under load. A transverse pull on the carriage
            # mobilizes static-friction patches without releasing the bearings.
            a0,A0=pose(root)
            vec0=A0@np.array(([1.,.61,.36] if not wheel else [.38,1.,.26]) if not trial else [-.72,-.82,.41])
            w.force(root,vec0*root_mass*(6.7 if i<96 else -5.3),a0)
        if hinge:
            u=norm(np.cross(axis,np.eye(3)[np.argmin(abs(axis))]))
            arm=max(.015,min(lever,.38))
            amp=(1+trial)*max(.035,mass*lever*lever*1.75,j['damp']*.9,j['spring']*.06)*direction*(1.,3.,8.,18.)[min(i//32,3)]
            f=np.cross(axis,u)*(amp/arm)
            w.force(k,f,p+arm*u);w.force(k,-f,p)
        else:w.force(k,direction*axis*max(.58,mass*2.,j['damp']*.13,j['spring']*threshold*2.),p)
        w.step();delta=joint(k)-start
        if hinge:delta=(delta+180.)%360.-180.
        trace.append(round(delta,7))
        if abs(delta)>max(2.5*threshold,2.5 if hinge else .009):break
    w.stop()
    return dict(passed=max(map(abs,trace))>threshold,threshold=threshold,values=trace,preconditions=prep,protocol='loaded rolling plus torque' if (caster or wheel) else 'increasing bounded load, 32 steps per tier',
                unit='deg' if hinge else 'm',peak=max(trace,key=abs))
def trials(w):
    drag={};travel_results={};responses={}
    replay=MODE=='portable'
    selected=cfg.get('subset') or keys
    settings=carb.settings.get_settings()
    old=(settings.get('/physics/forceGrab'),settings.get('/physics/pickingForce'))
    settings.set_bool('/physics/forceGrab',True)
    try:
        for i,k in enumerate(selected):
            tries=[]
            for trial,power in enumerate([1.,8.,8.,8.]):
                try:r=grab(w,k,power,trial)
                except RuntimeError as ex:r=dict(passed=False,reason=str(ex))
                tries.append(r)
                if r['passed']:break
            drag[k]=dict(attempts=tries,passed=r['passed'])
            if not r['passed'] or i%8==0:log('drag',i,k,r['passed'],r.get('peak'),power)
            write('drag.json',drag)
    finally:
        settings.set_bool('/physics/forceGrab',bool(old[0]))
        settings.set_float('/physics/pickingForce',float(old[1] or 1.))
    for i,k in enumerate(selected):
        if k not in links:continue
        if not active(k):
            r=impulses(w,k)
            if not r['passed']:
                before=r
                r=impulses(w,k,1)
                r['previous']=before
            responses[k]=r
            log('response',k,responses[k]['passed'],responses[k]['peak'])
            continue
        tests=[]
        for gain in (1.,.68,1.45,1.85):
            try:r=travel(w,k,gain)
            except RuntimeError as ex:r=dict(passed=False,reason=str(ex))
            tests.append(r)
            if r['passed']:break
        travel_results[k]=dict(attempts=tests,passed=r['passed'])
        log('travel',i,k,r['passed'],[(round(t['outbound']['end'],5),round(t['returning']['end'],5)) for t in r.get('tests',[])])
        write('travel.json',travel_results)
    for name,obj in [('drag',drag),('travel',travel_results),('response',responses)]:write(name+'.json',obj)
    return {name:dict(tested=len(obj),failed=[k for k,v in obj.items() if not v['passed']],
                       passed=all(v['passed'] for v in obj.values())) for name,obj in [('drag',drag),('travel',travel_results),('response',responses)]}

def payload_setup(k,permitted):
    p,R=pose(k)
    result=[]
    for key in permitted:
        b=moving[key];q,Q=pose(key)
        center_local=center(b)
        anchor=R.T@(q+Q@center_local-p)
        result.append((key,float(b['mass']),center_local,anchor))
    return result

def payload_lift(k,group,frame,p,Q):
    """Ramp up additional weight support at the overlying centres of mass.

    The only actuator is the target. Reduce the estimate when the overlying
    contact starts sliding away or separating. Never prescribe a pose.
    """
    factor=min(1.,max(0.,(frame-12)/24))
    newtons=0.;point=np.zeros(3)
    if not factor:return 0.,p
    for name,kg,local,anchor in group:
        x,R=pose(name)
        pt=x+R@local
        change=Q.T@(pt-p)-anchor
        scale=math.dist(change[:2],(0.,0.))/.09+abs(change[2])/.025
        weight=factor*9.81*kg*max(0.,min(1.,1.2-scale))
        newtons+=weight
        point+=weight*pt
    return (newtons,point/newtons) if newtons else (0.,p)

def stress(w):
    cases=cfg.get('stress',[])
    full=[]
    for i,case in enumerate(cases):
        w.start(65)
        k=case['id'];action=case['action'];mass=moving[k]['mass']
        start,R=pose(k)
        fit=items[k].get('padded_contact',{})
        mid=np.asarray(fit.get('test_center',np.mean([s['c'] for s in items[k]['shapes']],axis=0)),float)
        height=fit.get('test_height',max(s['s'][2] for s in items[k]['shapes']))
        carried=payload_setup(k,case.get('payload',[]))
        frames=[];peak=0.;supplement=[]
        for f in range(410):
            p,Q=pose(k)
            if f<76:
                direction=R@np.array([.63,-.82,0.])
                aim=p+Q@mid
                if action=='lift':force=mass*(direction*1.75+np.array([0,0,11.78]))
                elif action=='release':force=mass*np.array([0.,0.,12.38])
                else:
                    tip=np.array(mid);tip[2]+=height*.34
                    aim=p+Q@tip;force=mass*(direction*5.75+np.array([0.,0.,4.95]))
                w.force(k,force,aim)
                if carried:
                    lift,at=payload_lift(k,carried,f,p,Q)
                    supplement.append(round(float(lift),6))
                    if lift>0:w.force(k,[0.,0.,lift],at)
            w.step()
            frames.append(frame_all())
            peak=max(peak,float(np.linalg.norm(pose(k)[0]-start)))
        w.stop()
        name='stress_%02d'%i
        capture(name,frames)
        full.append(dict(name=name,id=k,action=action,steps=len(frames),peak_m=peak,passed=peak>.002))
        if carried:
            full[-1].update(payload=case['payload'],carried_kg=sum(q[1] for q in carried),
                            payload_up_n=supplement)
        log('stress',k,action,round(peak,5))
    write('stress.json',full)
    return full

def demo(w):
    # Resimulate representative actions and capture the genuine physics frames,
    # including approach and release. Only sample frame 4,8,... at 30 Hz for video.
    clips=[];timeline=[]
    shots=cfg.get('shots',[])
    for idx,shot in enumerate(shots):
        k=shot['id'];N=shot['frames'];length=N*4
        frames=[]
        if shot['action']=='cycle':
            p=cfg;prior=prepare(w,k)
            a=motor(w,k,span(links[k]),timeout=length/120*.47,save=frames)
            b=motor(w,k,0.,timeout=length/120*.47,save=frames)
            while len(frames)<length:
                w.step();frames.append(frame_all())
            w.stop()
        else:
            settings=carb.settings.get_settings()
            settings.set_bool('/physics/forceGrab',True)
            settings.set_float('/physics/pickingForce',1.)
            results=json.loads((OUT/'drag.json').read_text('utf8'))[k]['attempts']
            d=grab(w,k,results[-1].get('force_coefficient',1.),len(results)-1,record=frames,nframes=length)
        need(frames,'no sampled action '+k)
        used=min(length,len(frames))
        sample_ids=list(range(3,used,4))
        valid=len(sample_ids)
        need(valid==N,'demo trace coverage')
        timeline.extend(frames[x] for x in sample_ids)
        clips.append(dict(**shot,physics_frames=used,unique_time_samples=valid,held_frames=N-valid,start=len(timeline)-N))
        log('shot',idx,k,valid,N)
    if timeline:capture('demo',timeline)
    write('shots.json',clips)
    return clips
def kit(play=True,render=True):
    ctx=omni.usd.get_context();need(ctx.open_stage(USD.as_posix()),'Kit stage open failed')
    for n in range(20):app.update()
    stage=ctx.get_stage();stage.SetEditTarget(stage.GetSessionLayer())
    tl=omni.timeline.get_timeline_interface()
    report=[];renders=[]
    if play:
        initial=np.array([poses0[k][0] for k in keys])
        for t in range(2):
            samples=[];dt=[]
            def tick(d):
                dt.append(float(d))
            cb=phy.subscribe_physics_step_events(tick);tl.play()
            for _ in range(1400):
                old=len(dt);app.update()
                if len(dt)>old:samples.append(np.linalg.norm(np.array([pose(k)[0] for k in keys])-initial,axis=1)*1000)
                if len(dt)>=480:break
            cb=None;tl.stop()
            for _ in range(12):app.update()
            m=np.array(samples)
            peak=float(m.max()) if m.size else 1e9
            entry=dict(index=t+1,steps=len(dt),samples=len(m),elapsed_s=sum(dt),max_mm=peak,peak_body=keys[int(m.max(0).argmax())] if m.size else None,
                       min_dt=min(dt or [0]),max_dt=max(dt or [0]),passed=len(dt)>=480 and peak<2.0 and sum(dt)>3.9)
            report.append(entry);log('Play/Stop',entry);write('play.json',report)
    if render:
        import omni.replicator.core as rep
        from PIL import Image
        for i,name in enumerate(cfg.get('views',['Reference'])):
            w=1344 if i==0 else 960
            h=round(w/(scene.get('aspect',4/3) if i==0 else 4/3)/2)*2
            rp=rep.create.render_product('/World/Cameras/'+name,(w,h))
            ann=rep.AnnotatorRegistry.get_annotator('rgb');ann.attach(rp)
            for _ in range(12):rep.orchestrator.step(rt_subframes=2,delta_time=0,pause_timeline=True)
            arr=ann.get_data()
            if isinstance(arr,dict):arr=arr['data']
            img=np.asarray(arr,dtype=np.uint8).reshape(h,w,-1)[:,:,:3]
            filename='rtx_'+name+'.png'
            Image.fromarray(img).save(OUT/filename)
            rec=dict(file=filename,dims=[w,h],mean=float(img.mean()),std=float(img.std()),black=float((img.max(2)<5).mean()),
                 white=float((img.min(2)>251).mean()),sha256=digest(OUT/filename))
            rec['passed']=12<rec['mean']<244 and rec['std']>9. and rec['black']<.62 and rec['white']<.38
            log('RTX',rec);renders.append(rec)
            ann.detach(rp);rp.destroy()
            for n in range(3):app.update()
        write('rtx.json',renders)
    stage=None;ctx.close_stage()
    for _ in range(6):app.update()
    return report,renders

def exposure_bracket():
    """Temporary photometric study. Never step physics or write the source stage."""
    import omni.replicator.core as rep
    from PIL import Image
    ctx=omni.usd.get_context()
    need(ctx.open_stage(USD.as_posix()),'meter stage open failed')
    for _ in range(20):app.update()
    stage=ctx.get_stage()
    session=stage.GetSessionLayer()
    stage.SetEditTarget(session)
    lights=stage.GetPrimAtPath('/World/Lights')
    attrs=[p.GetAttribute('inputs:intensity') for p in lights.GetChildren()]
    need(attrs and all(a.IsValid() for a in attrs),'missing light intensity')
    original=[float(a.Get()) for a in attrs]
    w=672;h=2*round(w/scene.get('aspect',4/3)/2)
    rp=rep.create.render_product('/World/Cameras/Reference',(w,h))
    ann=rep.AnnotatorRegistry.get_annotator('rgb');ann.attach(rp)
    samples=[]
    try:
        for i,scale in enumerate((1.,.5,2.,4.,8.)):
            need(stage.GetEditTarget().GetLayer()==session,'non-session meter')
            for a,value in zip(attrs,original):
                need(a.Set(float(scale*value)),'light preview override')
            for _ in range(12 if i==0 else 8):
                rep.orchestrator.step(rt_subframes=2,delta_time=0,pause_timeline=True)
            data=ann.get_data()
            if isinstance(data,dict):data=data['data']
            a=np.asarray(data,dtype=np.uint8).reshape(h,w,-1)[:,:,:3].copy()
            name='meter_%02d.png'%i
            Image.fromarray(a).save(OUT/name)
            samples.append(dict(index=i,file=name,scale=scale,sha256=digest(OUT/name),
                                dims=[w,h],mean=float(a.mean()),std=float(a.std())))
            log('meter',scale,round(float(a.mean()),3))
    finally:
        ann.detach(rp);rp.destroy()
        stage=None;ctx.close_stage()
        for _ in range(6):app.update()
    need(digest(USD)==cfg['sha256'],'meter changed the input')
    return samples

def run():
    clock=time.perf_counter()
    if MODE=='meter':
        samples=exposure_bracket()
        write('result.json',dict(mode=MODE,status='DONE',sha256=digest(USD),worker_sha256=digest(Path(__file__)),
                                 bracket=samples,wall_s=round(time.perf_counter()-clock,3)))
        return
    w=World(USD)
    report=dict(model='NVIDIA Isaac Sim / omni.physx',kit=carb.settings.get_settings().get('/app/version'),
                usd_version=Usd.GetVersion(),worker_sha256=digest(Path(__file__)),sha256=digest(USD),mode=MODE,
                counts=dict(dynamic=len(keys),joints=len(links),free=len(roots)),status='RUNNING')
    try:
        rest=gravity(w,1200 if MODE!='portable' else 240)
        report['gravity']={k:v for k,v in rest.items() if k!='per_body'}
        write('result.json',report)
        if rest['passed']:
            report.update(trials(w))
            if MODE=='full' and all(report[n]['passed'] for n in ('drag','travel','response')):
                report['stress']=stress(w)
                report['shots']=demo(w)
    finally:w.close()
    if MODE=='full' and rest['passed']:
        report['play'],report['renders']=kit()
    need(cfg['sha256']==digest(USD),'source USD was changed')
    report.update(status='DONE',wall_s=round(time.perf_counter()-clock,3))
    write('result.json',report)
    log('DONE',MODE,report['wall_s'])
try:run()
except Exception as ex:
    traceback.print_exc();write('error.json',dict(reason=str(ex),trace=traceback.format_exc()[-4000:]))
    log('FAILED')
finally:app.close()
