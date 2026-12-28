"""Standalone RTX worker self-test. Uses synthetic in-memory USD only."""
from pathlib import Path
import math,json,sys,traceback
KITROOT=Path(__file__).resolve().parent/'kit-state';KITROOT.mkdir(exist_ok=True)
from isaacsim import SimulationApp
app=SimulationApp(dict(headless=True,width=512,height=384,renderer='RaytracedLighting',multi_gpu=False,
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

def test():
    count=192;nx=16
    names=['/World/Objects/group_%02d_link_%04d'%(i//5,i) for i in range(count)]
    def identifiers():
        return [PhysicsSchemaTools.sdfPathToInt(Sdf.Path(n)) for n in names]
    old=identifiers()
    # Emulate the delay between module loading and actual stage opening.
    junk=[Sdf.Path('/Fixture/part_%d'%i) for i in range(800)]
    stage=Usd.Stage.CreateInMemory()
    UsdGeom.SetStageMetersPerUnit(stage,1.)
    UsdGeom.SetStageUpAxis(stage,UsdGeom.Tokens.z)
    scene=UsdPhysics.Scene.Define(stage,'/World/Simulation')
    scene.CreateGravityMagnitudeAttr(0.)
    PhysxSchema.PhysxSceneAPI.Apply(scene.GetPrim()).CreateTimeStepsPerSecondAttr(120)
    for i,name in enumerate(names):
        ob=UsdGeom.Cube.Define(stage,name);ob.CreateSizeAttr(.075)
        ob.AddTranslateOp().Set((i%nx*.35,i//nx*.35,.5))
        UsdPhysics.RigidBodyAPI.Apply(ob.GetPrim())
        UsdPhysics.MassAPI.Apply(ob.GetPrim()).CreateMassAttr(1.)
        UsdPhysics.CollisionAPI.Apply(ob.GetPrim())
    stage.SetEditTarget(stage.GetSessionLayer());cache=UsdUtils.StageCache.Get()
    sid=cache.Insert(stage).ToLongInt()
    bound=[stage.GetPrimAtPath(k).GetPath() for k in names]
    now=[PhysicsSchemaTools.sdfPathToInt(p) for p in bound]
    delta=[i for i,(a,b) in enumerate(zip(old,now)) if a!=b]
    print('PATH_CHECK',len(names),len(set(old)),len(set(now)),len(delta),delta[:12],flush=True)
    assert len(set(now))==count
    assert all(str(PhysicsSchemaTools.intToSdfPath(v))==name for v,name in zip(now,names))
    def pos(k):return np.array(phy.get_rigidbody_transformation(k)['position'],float)
    dt=1/120.
    for n in range(8):
        stage.GetSessionLayer().Clear();assert sim.attach_stage(sid)
        try:
            assert identifiers()==now
            for m in range(30):sim.simulate(dt,m*dt);sim.fetch_results()
            initial=np.array([pos(k) for k in names])
            for i,name in enumerate(names):
                point=carb.Float3(*initial[i])
                sim.wake_up(sid,now[i])
                sim.apply_force_at_pos(sid,now[i],carb.Float3(144.*(1 if (n+i)%2==0 else -1),0.,0.),point,'Force')
            sim.simulate(dt,30*dt);sim.fetch_results()
            step=np.array([pos(k) for k in names])-initial
            dx=step[:,0]*np.where((n+np.arange(count))%2==0,1.,-1.)
            ok=(dx>.0098)&(dx<.0102)
            print('FORCE_CHECK',n,int(ok.sum()),len(ok),float(dx.min()),float(dx.max()),flush=True)
            assert ok.all(),'target force measurement mismatch'
        finally:sim.detach_stage()
    cache.Erase(stage)
    print('BINDING_PASSED',count*8,flush=True)
try:test()
except Exception:traceback.print_exc();print('BINDING_FAILED',flush=True)
finally:app.close()
