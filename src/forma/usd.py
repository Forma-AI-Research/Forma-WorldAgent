"""Portable OpenUSD assembly with UsdPhysics, PhysX, preview surfaces and relative maps."""
from pathlib import Path
import math,sys,numpy as np
from scipy.spatial.transform import Rotation
from pxr import Gf,Usd,UsdGeom as G,UsdPhysics as P,UsdShade as S,UsdLux,Vt,Sdf
from .common import read,dump,sha,require
from .assembly import by_id
from .optics import basis,focal
T=Sdf.ValueTypeNames
ROOT='/World'
def vf(v):return Gf.Vec3f(*map(float,v))
def quat(R):
    x,y,z,w=Rotation.from_matrix(R).as_quat()
    return Gf.Quatf(float(w),float(x),float(y),float(z))
def orient(a,p,R):
    a.AddTranslateOp().Set(Gf.Vec3d(*map(float,p)))
    # OpenUSD resolves orient via a rotation angle. Float32 w is ill-conditioned
    # near identity (even 1 degree can miss by >2e-6). Author doubles for xforms.
    x,y,z,w=Rotation.from_matrix(R).as_quat()
    a.AddOrientOp(G.XformOp.PrecisionDouble).Set(Gf.Quatd(float(w),float(x),float(y),float(z)))
def attr(p,k,t,v,uniform=False):
    return p.CreateAttribute(k,t,custom=False,variability=Sdf.VariabilityUniform if uniform else Sdf.VariabilityVarying).Set(v)
def lin(color):
    v=np.array([int(color[i:i+2],16)/255. for i in (1,3,5)])
    return np.where(v>.04045,((v+.055)/1.055)**2.4,v/12.92)
def opacity(m):
    if m['kind']=='sheer':return .57
    if m['name']=='diffuser':return .88
    return .43 if m['name'].endswith('_glass') else .32

def preview(stage,m):
    path=ROOT+'/Looks/'+m['name']
    mat=S.Material.Define(stage,path)
    main=S.Shader.Define(stage,path+'/Surface')
    main.CreateIdAttr('UsdPreviewSurface')
    mat.CreateSurfaceOutput().ConnectToSource(main.CreateOutput('surface',T.Token))
    col=lin(m['color'])
    main.CreateInput('metallic',T.Float).Set(float(m['metallic']))
    if m['kind'] in ('glass','sheer'):
        main.CreateInput('opacity',T.Float).Set(opacity(m));main.CreateInput('ior',T.Float).Set(1.47)
    if m['kind'] in ('screen','light'):
        main.CreateInput('emissiveColor',T.Color3f).Set(vf(col*(.23 if m['kind']=='screen' else 1.17)*m.get('emission_gain',1.)))
    st=S.Shader.Define(stage,path+'/UV')
    st.CreateIdAttr('UsdPrimvarReader_float2');st.CreateInput('varname',T.String).Set('st')
    for k,slot,dtype in [('color','diffuseColor',T.Color3f),('normal','normal',T.Normal3f),('rough','roughness',T.Float)]:
        tex=S.Shader.Define(stage,path+'/'+k)
        tex.CreateIdAttr('UsdUVTexture')
        tex.CreateInput('file',T.Asset).Set(Sdf.AssetPath('./textures/'+m['name']+'_'+k+'.png'))
        tex.CreateInput('st',T.Float2).ConnectToSource(st.CreateOutput('result',T.Float2))
        tex.CreateInput('sourceColorSpace',T.Token).Set('sRGB' if k=='color' else 'raw')
        for ax in 'ST':tex.CreateInput('wrap'+ax,T.Token).Set('repeat')
        if k=='normal':
            tex.CreateInput('scale',T.Float4).Set(Gf.Vec4f(2,2,2,1))
            tex.CreateInput('bias',T.Float4).Set(Gf.Vec4f(-1,-1,-1,0))
        main.CreateInput(slot,dtype).ConnectToSource(tex.CreateOutput('r' if k=='rough' else 'rgb',T.Float if k=='rough' else T.Float3))
    return mat
def visual(stage,geo,info,palette,mats):
    k=info['key'];path=ROOT+'/Objects/'+info['body']+'/Visual/'+k
    v,f,n,u=[np.ascontiguousarray(geo[k+t]) for t in 'vfnu']
    mesh=G.Mesh.Define(stage,path)
    mesh.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(v))
    mesh.CreateExtentAttr([vf(v.min(0)),vf(v.max(0))])
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(f),3,dtype='i')))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(f.ravel()))
    mesh.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(n));mesh.SetNormalsInterpolation('faceVarying')
    G.PrimvarsAPI(mesh).CreatePrimvar('st',T.TexCoord2fArray,'faceVarying').Set(Vt.Vec2fArray.FromNumpy(u))
    mesh.CreateSubdivisionSchemeAttr('none');mesh.CreateOrientationAttr('rightHanded');mesh.CreateDoubleSidedAttr(True)
    mat=info['mat'];m=palette[mat]
    mesh.CreateDisplayColorAttr([vf(lin(m['color']))])
    if m['kind'] in ('glass','sheer'):mesh.CreateDisplayOpacityAttr([opacity(m)])
    S.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mats[mat])
def physics(stage):
    sc=P.Scene.Define(stage,ROOT+'/PhysicsScene')
    sc.CreateGravityDirectionAttr(vf((0,0,-1)));sc.CreateGravityMagnitudeAttr(9.81)
    p=sc.GetPrim();p.AddAppliedSchema('PhysxSceneAPI')
    for kind,t,v in [('timeStepsPerSecond',T.UInt,120),('solverType',T.Token,'TGS'),('broadphaseType',T.Token,'MBP'),
                     ('enableCCD',T.Bool,True),('enableGPUDynamics',T.Bool,False),('enableSceneQuerySupport',T.Bool,True),
                     ('enableEnhancedDeterminism',T.Bool,True),('enableStabilization',T.Bool,False),
                     ('frictionOffsetThreshold',T.Float,.002),('frictionCorrelationDistance',T.Float,.006),
                     ('minPositionIterationCount',T.UInt,24),('minVelocityIterationCount',T.UInt,6)]:
        attr(p,'physxScene:'+kind,t,v,kind.startswith('min') or t==T.Token)
def contact(stage,mu):
    path=ROOT+'/Contacts/mu_'+str(round(mu*1000))
    if stage.GetPrimAtPath(path):return S.Material.Get(stage,path)
    mat=S.Material.Define(stage,path);api=P.MaterialAPI.Apply(mat.GetPrim())
    api.CreateStaticFrictionAttr(float(mu));api.CreateDynamicFrictionAttr(float(mu*.84));api.CreateRestitutionAttr(.005)
    return mat
def body(stage,b):
    path=ROOT+'/Objects/'+b['id']
    ob=G.Xform.Define(stage,path);p=ob.GetPrim()
    orient(ob,b['p'],b['R']);G.Scope.Define(stage,path+'/Visual')
    p.SetCustomDataByKey('module',b['module'])
    soft=any(v['t']=='soft' for v in b['vis']) or bool(b.get('padded_contact'))
    wheel=any(s.get('type')=='wheel' for s in b['shapes'])
    profile=int(b.get('contact_profile',0))
    # Thin plates under a load need a contact skin finer than their thickness
    # and enough solver iterations to retain it during a dynamic impact.
    d0=np.array(b['shapes'][0]['s']) if len(b['shapes'])==1 else np.ones(3)
    sheet=b['mass']>0 and not b.get('joint') and .002<=d0[2]<=.015 and min(d0[:2])>30*d0[2]
    if b['mass']>0:
        rb=P.RigidBodyAPI.Apply(p);rb.CreateRigidBodyEnabledAttr(True);rb.CreateKinematicEnabledAttr(False);rb.CreateStartsAsleepAttr(False)
        mass=P.MassAPI.Apply(p);mass.CreateMassAttr(float(b['mass']))
        if b.get('com') is not None:mass.CreateCenterOfMassAttr(vf(b['com']))
        p.AddAppliedSchema('PhysxRigidBodyAPI')
        # Twin rollers share a heavily loaded pivot. Resolve the light axle
        # and tire contacts with extra iterations at the same fixed time step.
        for name,t,v in [('solverPositionIterationCount',T.Int,84 if wheel else (64 if sheet else 36)),
                         ('solverVelocityIterationCount',T.Int,22 if wheel else (16 if sheet else 10)),
                         ('enableCCD',T.Bool,True),('enableSpeculativeCCD',T.Bool,soft or bool(profile)),('maxDepenetrationVelocity',T.Float,1.),
                         ('linearDamping',T.Float,.22),('angularDamping',T.Float,1.65 if soft else .32),
                         ('maxLinearVelocity',T.Float,9.),('maxAngularVelocity',T.Float,2160. if wheel else (380. if soft else 780.))]:
            attr(p,'physxRigidBody:'+name,t,v)
    coll=G.Xform.Define(stage,path+'/Colliders');coll.CreatePurposeAttr('guide')
    mu=float(b['friction']);mat=contact(stage,mu)
    for i,s in enumerate(b['shapes']):
        name=path+'/Colliders/p%04d'%i
        d=np.array(s['s'],float)
        if s.get('type')=='wheel':
            g=G.Cylinder.Define(stage,name);g.CreateHeightAttr(float(d[0]));g.CreateAxisAttr('X');g.CreateRadiusAttr(float(d[1]/2))
            g.CreateExtentAttr([vf(-d/2),vf(d/2)]);orient(g,s['c'],s['R'])
        else:
            g=G.Cube.Define(stage,name);g.CreateSizeAttr(1.)
            g.CreateExtentAttr([Gf.Vec3f(-.5),Gf.Vec3f(.5)]);orient(g,s['c'],s['R'])
            g.AddScaleOp(G.XformOp.PrecisionDouble).Set(Gf.Vec3d(*map(float,d)))
        q=g.GetPrim()
        P.CollisionAPI.Apply(q).CreateCollisionEnabledAttr(True)
        S.MaterialBindingAPI.Apply(q).Bind(mat,materialPurpose='physics')
        q.AddAppliedSchema('PhysxCollisionAPI')
        attr(q,'physxCollision:contactOffset',T.Float,(.062 if profile==1 else .081) if profile else (.052 if soft else (.004 if sheet else .00128)))
        rest=.00067 if soft else (.00024 if wheel else (.000345 if sheet else .00013))
        attr(q,'physxCollision:restOffset',T.Float,rest+.000105*min(2,profile))

def joint(stage,items,b):
    j=b['joint'];parent=items[j['parent']]
    h=j['type']=='hinge'
    link=(P.RevoluteJoint if h else P.PrismaticJoint).Define(stage,ROOT+'/Joints/'+b['id'])
    link.CreateBody0Rel().SetTargets([ROOT+'/Objects/'+parent['id']])
    link.CreateBody1Rel().SetTargets([ROOT+'/Objects/'+b['id']])
    link.CreateLocalPos0Attr(vf(j['pivot']));link.CreateLocalPos1Attr(Gf.Vec3f(0))
    # Both joint frames share the same world axis, including rotated parent frames.
    x=np.asarray(j['axis'],float)
    y=np.cross(np.eye(3)[np.argmin(abs(x))],x);y/=np.linalg.norm(y)
    frame0=np.column_stack((x,y,np.cross(x,y)))
    frame1=np.array(b['R']).T@parent['R']@frame0
    link.CreateAxisAttr('X');link.CreateLocalRot0Attr(quat(frame0));link.CreateLocalRot1Attr(quat(frame1))
    link.CreateJointEnabledAttr(True)
    link.CreateCollisionEnabledAttr(False)
    if not (h and j['high']-j['low']>=700):
        link.CreateLowerLimitAttr(float(j['low']));link.CreateUpperLimitAttr(float(j['high']))
    drive=P.DriveAPI.Apply(link.GetPrim(),'angular' if h else 'linear')
    drive.CreateTypeAttr('force')
    target=float(j.get('neutral_deg',0.))
    if target:
        from .stability import bound
        require(h and 0<abs(target)<=bound(b)+1.e-10,'invalid drive offset')
    drive.CreateTargetPositionAttr(target);drive.CreateTargetVelocityAttr(0.)
    # Front-end quantities are SI per radian. USD angular drive coefficients use degrees.
    factor=math.pi/180 if h else 1.
    drive.CreateStiffnessAttr(float(j['spring'])*factor);drive.CreateDampingAttr(float(j['damp'])*factor)
    drive.CreateMaxForceAttr(float(max(3.5,b['mass']*24.) if h else max(14.,b['mass']*70.)))
def lights_camera(stage,sc):
    for i,c in enumerate([sc['camera']]+sc.get('views',[])):
        camera=G.Camera.Define(stage,ROOT+'/Cameras/'+('Reference' if i==0 else 'Detail%02d'%i))
        camera.CreateProjectionAttr('perspective');camera.CreateFocalLengthAttr(float(focal(c)))
        camera.CreateHorizontalApertureAttr(36.)
        camera.CreateVerticalApertureAttr(float(36/(sc['aspect'] if not i else 4/3)))
        camera.CreateClippingRangeAttr(Gf.Vec2f(.015,120));camera.CreateFocusDistanceAttr(2.85)
        orient(camera,c['p'],basis(c))
    for i,l in enumerate(sc['lights']):
        lamp=UsdLux.RectLight.Define(stage,ROOT+'/Lights/'+l['name']+'_%02d'%i)
        lamp.CreateWidthAttr(float(l['size'][0]));lamp.CreateHeightAttr(float(l['size'][1]))
        lamp.CreateNormalizeAttr(True);lamp.CreateColorAttr(vf(l['color']))
        lamp.CreateIntensityAttr(float(l['power'])*sc.get('rtx_factor',108.)*(2**float(sc['exposure'])))
        lamp.CreateSpecularAttr(.72);lamp.CreateDiffuseAttr(1.)
        z=np.array(l['p'])-l['target'];z/=np.linalg.norm(z)
        x=np.cross((0,0,1) if abs(z[2])<.995 else (0,1,0),z);x/=np.linalg.norm(x)
        orient(lamp,l['p'],np.column_stack((x,np.cross(z,x),z)))
    env=UsdLux.DomeLight.Define(stage,ROOT+'/Lights/Sky')
    env.CreateColorAttr(vf(sc.get('sky_color',[.87,.92,1.])))
    sky=sc.get('sky_gain',1.)*(2**float(sc['exposure']) if 'sky_gain' in sc else 1.)
    env.CreateIntensityAttr(102.*sc.get('rtx_factor',108.)/108.*sky)
def export(root):
    sc=read(root/'scene.json');sc.setdefault('aspect',4/3)
    stage=Usd.Stage.CreateNew(str(root/'scene.usd'))
    G.SetStageUpAxis(stage,G.Tokens.z);G.SetStageMetersPerUnit(stage,1.);P.SetStageKilogramsPerUnit(stage,1.)
    stage.SetTimeCodesPerSecond(120.);stage.SetFramesPerSecond(30.)
    world=G.Xform.Define(stage,ROOT)
    stage.SetDefaultPrim(world.GetPrim());stage.GetRootLayer().documentation='Forma WorldAgent | metric indoor scene | PhysX'
    for ns in ['Objects','Looks','Contacts','Cameras','Joints','Lights']:G.Scope.Define(stage,ROOT+'/'+ns)
    from .rtx_transfer import transfer
    physics(stage);lights_camera(stage,transfer(sc,root));items=by_id(sc)
    palette={m['name']:m for m in sc['palette']};mats={k:preview(stage,m) for k,m in palette.items()}
    for b in sc['bodies']:body(stage,b)
    for b in sc['bodies']:
        if b['joint']:joint(stage,items,b)
    with np.load(root/'meshes.npz',allow_pickle=False) as geo:
        for info in read(root/'meshes.json'):visual(stage,geo,info,palette,mats)
    stage.GetRootLayer().Save()
    print('USD',Usd.GetVersion(),sha(root/'scene.usd'),flush=True)
if __name__=='__main__':export(Path(sys.argv[1]).resolve())
