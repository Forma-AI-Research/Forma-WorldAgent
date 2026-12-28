"""Re-read authored files. Exporter success is never used as evidence of a pass."""
import sys,os,math
import numpy as np
from pathlib import Path
from pxr import Usd,UsdGeom as G,UsdPhysics as P,UsdShade as S,UsdValidation as V,UsdUtils
from .assembly import summary,by_id
from .common import read,dump,require,sha
from .contacts import inspect
from .optics import basis,focal

def check(root,geom=True):
    root=root.resolve()
    sc=read(root/'scene.json');stage=Usd.Stage.Open(str(root/'scene.usd'));s=summary(sc)
    require(str(stage.GetDefaultPrim().GetPath())=='/World','invalid default prim')
    require(G.GetStageMetersPerUnit(stage)==P.GetStageKilogramsPerUnit(stage)==1 and G.GetStageUpAxis(stage)=='Z','SI / Z')
    require(stage.GetTimeCodesPerSecond()==120.,'rate')
    ph=P.Scene.Get(stage,'/World/PhysicsScene')
    require(ph.GetGravityDirectionAttr().Get()[2]==-1 and abs(ph.GetGravityMagnitudeAttr().Get()-9.81)<.0001,'gravity')
    require(ph.GetPrim().GetAttribute('physxScene:timeStepsPerSecond').Get()==120,'PhysX rate')
    prims=list(stage.Traverse())
    bodies={p.GetName() for p in prims if p.HasAPI(P.RigidBodyAPI)}
    links={p.GetName() for p in prims if p.IsA(P.Joint)}
    shape_count=sum(p.HasAPI(P.CollisionAPI) for p in prims)
    bodies0=by_id(sc)
    require({k for k,b in bodies0.items() if b['mass']>0}==bodies,'wrong rigid bodies')
    require({k for k,b in bodies0.items() if b['joint']}==links,'joint count/identity')
    require(shape_count==s['colliders'],'collider count')
    def close(a,b,tag='attribute'):
        require(np.allclose(a,b,rtol=1e-6,atol=1e-6),tag+' readback mismatch')
    def transform(p,t,R,scale=None):
        m=np.array(G.Xformable(p).GetLocalTransformation()).T
        close(m[:3,3],t,'position')
        close(m[:3,:3],np.array(R)*(np.array(scale) if scale is not None else 1),'rotation')
    for k,b in bodies0.items():
        path='/World/Objects/'+k
        p=stage.GetPrimAtPath(path);transform(p,b['p'],b['R'])
        if k in bodies:
            rb=P.RigidBodyAPI(p)
            require(rb.GetRigidBodyEnabledAttr().Get() and not rb.GetKinematicEnabledAttr().Get() and not rb.GetStartsAsleepAttr().Get(),'dynamic')
            close(P.MassAPI(p).GetMassAttr().Get(),b['mass'],'mass')
            if b.get('com') is not None:close(P.MassAPI(p).GetCenterOfMassAttr().Get(),b['com'],'local mass center')
        group=stage.GetPrimAtPath(path+'/Colliders')
        require(G.Imageable(group).ComputePurpose()=='guide' and G.Imageable(group).ComputeVisibility()!='invisible','picking visibility')
        for i,box in enumerate(b['shapes']):
            co=stage.GetPrimAtPath(path+'/Colliders/p%04d'%i)
            require(P.CollisionAPI(co).GetCollisionEnabledAttr().Get(),'collision disabled')
            if box.get('type')=='wheel':
                g=G.Cylinder(co);transform(co,box['c'],box['R'])
                require(g.GetAxisAttr().Get()=='X','cylinder axis')
                close([g.GetHeightAttr().Get(),g.GetRadiusAttr().Get()],[box['s'][0],box['s'][1]/2],'cylinder')
            else:
                close(G.Cube(co).GetSizeAttr().Get(),1.);transform(co,box['c'],box['R'],box['s'])
        if k in links:
            j=b['joint'];h=j['type']=='hinge'
            typ=P.RevoluteJoint if h else P.PrismaticJoint
            obj=typ.Get(stage,'/World/Joints/'+k)
            require(obj and obj.GetJointEnabledAttr().Get(),'joint type or enabled')
            for f,key in ((obj.GetBody0Rel(),j['parent']),(obj.GetBody1Rel(),k)):
                require(list(map(str,f.GetTargets()))==['/World/Objects/'+key],'wrong endpoint')
            close(obj.GetLocalPos0Attr().Get(),j['pivot'],'pivot');close(obj.GetLocalPos1Attr().Get(),[0,0,0])
            close(obj.GetLocalRot0Attr().Get().Transform((1,0,0)),j['axis'],'joint axis')
            drive=P.DriveAPI(obj.GetPrim(),'angular' if h else 'linear')
            require(drive and drive.GetTypeAttr().Get()=='force','missing force drive')
            scale=math.pi/180 if h else 1.
            close(drive.GetTargetPositionAttr().Get(),j.get('neutral_deg',0.),'drive neutral')
            close(drive.GetTargetVelocityAttr().Get(),0.,'drive velocity')
            close(drive.GetStiffnessAttr().Get(),j['spring']*scale,'drive spring')
            close(drive.GetDampingAttr().Get(),j['damp']*scale,'drive damping')
            cap=max(3.5,b['mass']*24.) if h else max(14.,b['mass']*70.)
            close(drive.GetMaxForceAttr().Get(),cap,'drive force limit')
            if not(h and j['high']-j['low']>=700):
                close([obj.GetLowerLimitAttr().Get(),obj.GetUpperLimitAttr().Get()],[j['low'],j['high']],'travel')
    cam=G.Camera.Get(stage,'/World/Cameras/Reference')
    transform(cam.GetPrim(),sc['camera']['p'],basis(sc['camera']))
    close(cam.GetFocalLengthAttr().Get(),focal(sc['camera']))
    textures=read(root/'textures.json')
    images={t['file']:t['sha256'] for m in textures.values() for t in m.values()}
    layers,assets,missing=UsdUtils.ComputeAllDependencies(str(root/'scene.usd'))
    require(not missing and len(layers)==1,'unresolved USD dependencies')
    require({str(Path(a).resolve().relative_to(root)) for a in assets}==set(images),'texture list mismatch')
    for rel,h in images.items():require(sha(root/rel)==h,'map hash mismatch')
    for p in prims:
        if p.IsA(S.Shader):
            a=p.GetAttribute('inputs:file')
            if a:
                tex=a.Get()
                require(tex.path.startswith('./textures/') and Path(tex.resolvedPath).resolve().is_relative_to(root),'non-portable path')
    infos=read(root/'meshes.json')
    require(sum(p.IsA(G.Mesh) for p in prims)==len(infos),'render mesh count')
    triangles=0
    with np.load(root/'meshes.npz',allow_pickle=False) as geo:
        for m in infos:
            k=m['key'];path='/World/Objects/'+m['body']+'/Visual/'+k
            mesh=G.Mesh.Get(stage,path)
            require(mesh and mesh.GetNormalsInterpolation()=='faceVarying','normals')
            for a,tag in [(mesh.GetPointsAttr(),'v'),(mesh.GetFaceVertexIndicesAttr(),'f'),
                          (mesh.GetNormalsAttr(),'n'),(mesh.GetPrim().GetAttribute('primvars:st'),'u')]:
                target=geo[k+tag]
                require(np.array_equal(np.asarray(a.Get()).ravel(),target.ravel()),path+' '+tag+' changed')
            require(np.all(np.asarray(mesh.GetFaceVertexCountsAttr().Get())==3),'non triangulated output')
            require(str(mesh.GetPrim().GetRelationship('material:binding').GetTargets()[0])=='/World/Looks/'+m['mat'],'material binding')
            triangles+=m['triangles']
    validators=V.ValidationRegistry().GetOrLoadAllValidators()
    errors=V.ValidationContext(validators).Validate(stage)
    report=dict(usd_sha256=sha(root/'scene.usd'),usd_version=Usd.GetVersion(),units='m kg Z 120 Hz',counts=s,
                validation_rules=len(validators),messages=[e.GetErrorAsString() for e in errors],
                triangles=triangles,meshes=len(infos),textures=len(images),color_normal_uv_match=True)
    if geom:
        result=inspect(sc,root,181,stage)
        dump(root/'usd_contacts.json',result)
        report['geometry_pass']=result['passed']
    report['passed']=not errors and report.get('geometry_pass',True)
    dump(root/'usd_check.json',report)
    return report
if __name__=='__main__':print(check(Path(sys.argv[1])))
