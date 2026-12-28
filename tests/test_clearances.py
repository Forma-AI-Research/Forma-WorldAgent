"""Test the actual modeling interface, free topology, physical fitting and replay."""
import json,math
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from forma import fitting,clearance
from forma.common import Job,dump,read
from forma.assembly import build,by_id,execute
from forma.contacts import inspect
from forma.director import plan_scene,make_module,normalize
from forma.drafting import Studio,prove_actions
from forma.workshop import enforce,arrange
from forma.optics import project,corners

def build_example(job):
    import jsonschema
    image=job.root/'probe.png'
    Image.new('RGB',(1080,720),(68,119,117)).save(image)
    room=[4.28,5.1,2.9]
    cam=dict(p=[2.14,.50,1.38],yaw_deg=.00,down_deg=7.,roll_deg=0.,hfov=75.)
    records={};groups=[]
    for name,center,size,angle in [
        ('bench',[2.14,3.72,0.],[.81,.53,1.04],0),
        ('unseen',[2.12,3.11,0.],[.43,.32,.91],17),
        ('pennant',[.04,3.72,1.47],[.63,.04,.51],90)]:
        w,d,h=size
        pts=corners([-.5,-.5,0],[.5,.5,1])*size@fitting.turn(angle).T+center
        px,z=project(cam,pts,(1080,720))
        uv=px/[1.08,.72]
        rect=fitting.box_clip(np.r_[uv.min(0),uv.max(0)])
        group=dict(id=name,title=name,evidence='example',nominal=size,box=rect,
                   loose=['main'] if name!='pennant' else [],installed=['wall'] if name=='pennant' else [],
                   hinges=0,slides=int(name=='bench'),strokes=int(name=='bench'),motion='independent')
        label={'bench':'articulated','pennant':'flexible'}.get(name,'rigid')
        groups.append(dict(group,**{k:[dict(name=n,physical_type=label) for n in group[k]]
                                    for k in ('loose','installed')}))
        records[name]=dict(id=name,wall='free' if name!='pennant' else 'left',ground=center[2]==0,
                           gap=.020,center=center,size=size,yaw=angle,box=rect,profile='solid',
                           surface='none',surface_box=[0,0,0,0],divider='none',
                           primary=group['loose'] or group['installed'],details=[],
                           anchors=[dict(at=[-.5,-.5,0.],pixel=uv[0].tolist())])
    programs={
       'shell':"a=fixed('studio')\nmat('tone','#8899AC','plaster')\nbox(a,(W/2,D/2,-.04),(W,D,.08),'tone')\narea('light',(1,1,H-.1),(1,1,0),45,2)",
       'pennant':"a=fixed('wall')\nbox(a,(0,0,h/2),(w,d,h),'#BB5555')",
       'bench':"a=body('main',mass=25,support='floor')\nbox(a,(0,.03,h/2),(w,d-.06,h),'#777777')\nx=slide(a,'rail',(0,-d/2,h*.71),limits=(-.43,0))\nbox(x,(0,0,0),(w*.84,.035,.38),'#111111')",
       'unseen':"a=body('main',mass=1.2,support='floor')\nmat('tone','#12AC68','ceramic')\nloft(a,[(0,0,0,.12,.12),(0,0,h*.49,w/2,d/2),(.03,0,h,.04,.03)],'tone')\nproxy(a,(0,0,h/2),(w,d,h))"}
    class TestBrain:
        def ask(self,name,prompt,pairs=(),schema=None,**kw):
            if name=='survey':
                ans=dict(room=room,camera=cam,description='fixture',lighting='test',groups=groups[:2],
                         open_plenum_m=0,boundary=[],unknowns=[],enclosure=dict(classification='indoor',evidence='room',apertures=[],
                            finishes=dict(floor='flat',walls='plain',ceiling='plain',illumination='broad')))
            elif name in ('layout','place_missing'):
                ans=dict(objects=[records[k] for k in (['pennant'] if name=='place_missing' else ['bench','unseen'])],
                         room=room,camera_xyz=cam['p'],notes='')
            elif name=='projection_review':ans=dict(edits=[],missed=groups[2:],studies=[dict(id='unseen',shape='a tapered rim')],notes='')
            elif name=='inventory_detail':
                ans=dict(additions=[],actions=[dict(module='bench',parent='main',child='rail',role='drawer',requires=[])],
                         assumptions=[],structures=[],interiors=[dict(module='bench',parent='main',children=['rail'],
                            purpose='slide',accepts='no',construction='plate',space='none',basis='fixture')])
            elif name.startswith('author_'):return programs[name[7:]]
            else:raise AssertionError(name+': '+prompt[-450:])
            jsonschema.validate(ans,schema)
            return ans
    brain=TestBrain();brain.job=job
    survey,plan=plan_scene(brain,image,dict(size=[1080,720],hfov_35mm=None))
    assert [x['id'] for x in plan['modules']]==['shell','bench','unseen','pennant']
    assert read(job.root/'analysis/contract.json')==plan
    assert plan['modules'][1]['object_types']['main']['modeling_type']=='articulated'
    assert plan['modules'][3]['object_types']['wall']==dict(physical_type='flexible',modeling_type='rigid')
    assert survey['observations'][2]['physical_types']=={'wall':'flexible'}
    assert plan['modules'][2]['shape_study']=='a tapered rim'
    studio=Studio(brain,image,survey,plan);studio.author_all()
    return studio

def test_unseen_full_build_and_pack(tmp_path):
    st=build_example(Job(tmp_path))
    initial=build(st.plan,st.modules)
    assert not inspect(initial,None,41)['passed']
    sc=st.scene(tmp_path/'candidate')
    assert inspect(sc,None,181)['passed']
    assert len(sc['lights']) and len(sc['bodies'])==5
    assert by_id(sc)['bench_rail']['joint']['low']==-.43
    assert len(st.modules['unseen']['bodies'][0]['vis'][0]['verts'])==96
    assert {'shell_tone','unseen_tone'}<=set(v['name'] for v in sc['palette'])
    assert st.plan['placement_fit']['strategy']=='per-body swept envelopes'
    assert st.plan['placement_fit']['constraints']>0
    projection=read(tmp_path/'candidate/projection_check.json')
    assert all(r['primary']['actual'] for r in projection.values())
    assert all(r['primary']['goal'] for r in projection.values())
    assert arrange(read(tmp_path/'candidate/plan.json'),st.modules)==sc

def test_inventory_gate_and_no_prefab_operator(tmp_path):
    studio=build_example(Job(tmp_path));m=studio.module('bench')
    raw=studio.modules['bench']
    with pytest.raises(ValueError):enforce(studio.plan,dict(m,loose=['main','missing']),raw)
    with pytest.raises(ValueError):enforce(studio.plan,dict(m,min_hinges=1),raw)
    with pytest.raises(ValueError):prove_actions(raw,dict(bodies=raw['bodies'][:1]))
    for name in ('cabinet','caster','pull'):
        with pytest.raises(ValueError,match='NameError'):
            execute(studio.job,m,name+'()',studio.plan['room'],tmp_path/name)

@pytest.mark.parametrize('angle',[0.,-90.,33.,180.,64.])
def test_measured_clearance_moves_pivot_and_preserves_limit(tmp_path,angle):
    job=Job(tmp_path)
    mod=dict(id='part',mode='movable',origin=[2.,2.,0.],yaw_deg=angle)
    src="""a=body('base',support='floor')
box(a,(0,0,.5),(.5,.5,1),'#eeeeee')
b=slide(a,'plate',(0,-.258,.63),limits=(-.22,0))
box(b,(0,0,0),(.2,.021,.07),'#ABCDEF')
"""
    plan=dict(room=[4.,4.,3.],palette=[],modules=[mod],camera={})
    data=execute(job,mod,src,plan['room'],tmp_path/'probe')
    before=build(plan,{'part':data})
    assert not inspect(before,None,11)['passed']
    steps,sc=clearance.fit_joints(before)
    assert steps and inspect(sc,None,181)['passed']
    assert by_id(sc)['part_plate']['joint']['low']==-.22
    assert clearance.apply_local(build(plan,{'part':data}),steps)==sc
    assert np.linalg.norm(steps[0]['delta'])<.01

@pytest.mark.parametrize('angle',[0.,-90.,33.,180.,64.])
def test_roundtrip_screen_landmarks(angle):
    cam=dict(p=[3.26,.74,1.53],yaw_deg=-28.,down_deg=12.,roll_deg=1.,hfov=97.)
    test=np.array([[.25,.34,.27],[-.21,.016,.27]])@fitting.turn(angle).T+[2.14,3.39,0]
    uv,z=project(cam,test,(1200,900))
    for p,q in zip(uv/[1.2,.9],test):
        assert np.allclose(fitting.unproject(cam,p,4/3,q[2]),q[:2])

def test_large_angled_emitter_avoids_thin_surface():
    plan=dict(room=[4,6,3],modules=[dict(id='shell'),dict(id='mounted',ground=False,wall='back',size=[2,.19,2.5])])
    light=dict(name='area',p=[2,5.81,1.6],target=[1.8,3,.8],size=[1.8,1.65])
    body=dict(module='mounted',R=np.eye(3),p=[2.,5.75,1.3],shapes=[dict(s=[2,.18,2.5],R=np.eye(3),c=[0,0,0])],vis=[],id='mesh')
    sc=dict(lights=[light],bodies=[body])
    clearance.emitter_clearance(sc,plan)
    emitted=sc['lights'][0]
    assert emitted['p'][1]<=5.75-.09-.12
    assert emitted['target'][2]==emitted['p'][2] and emitted['target'][1]<emitted['p'][1]
    assert light['p']==[2,5.81,1.6]
    assert len(sc['emitter_clearances'])==1

def test_unrelated_fine_curve_is_bounded():
    from forma.geometry import swept
    t=np.linspace(0,1,72)
    pts=np.c_[.002*np.sin(t*12),np.zeros_like(t),t]
    v,f,uv,n=swept(pts,.0007)
    assert len(f)<1200 and np.isfinite(v).all()
    assert np.max(np.abs(np.linalg.norm(n,axis=1)-1.))<1.e-6
    assert np.max(np.min(np.linalg.norm(v[:,None,:]-pts[None,:,:],axis=2),axis=0))<.00071

def test_gravity_diagnostic_considers_whole_mechanism(tmp_path):
    job=Job(tmp_path)
    mod=dict(id='linkage',mode='movable',size=[.36,.48,.7],open_program=True,origin=[2.,2.,0.],yaw_deg=26.)
    src="""a=body('main',mass=4,support='floor')
box(a,(0,0,.28),(.25,.29,.56),'#848483')
q=hinge(a,'arm',(0,0,.62),'X',(0,35),mass=.15,com=O)
box(q,O,(.04,.08,.04),'#123456')
t=slide(q,'payload',(0,-.19,0),'Z',(-.018,0),mass=.13,com=O)
box(t,O,(.04,.04,.04),'#323231')"""
    sc=execute(job,mod,src,[4.,4.,3.],tmp_path/'linkage')
    x=clearance.static_loads(sc)
    assert [p['id'] for p in x]==['linkage_arm','linkage_payload']
    assert x[0]['generalized_gravity']==pytest.approx(.13*.19*9.81,abs=1e-6)
    assert x[0]['balance_loaded_com_delta_local_m']==pytest.approx([0,.13*.19/.28,0],abs=1.e-6)
    assert x[1]['generalized_gravity']==pytest.approx(-.13*9.81)
    # The diagnostic cannot change masses or limits, and a lower stop
    # actually resistive under the load is not predicted to drift.
    assert sc['bodies'][1]['joint']['low']==0 and sc['bodies'][2]['mass']==.13
    sc['bodies'][1]['joint'].update(low=-35,high=0)
    sc['bodies'][2]['joint'].update(low=0,high=.018)
    assert clearance.static_loads(sc)==[]

def test_light_meter_separates_sources_and_replays(tmp_path):
    from forma import lighting
    st=build_example(Job(tmp_path));before=st.scene(tmp_path/'first')
    groups=lighting.partition(before)
    assert [x['type'] for x in groups]==['ambient','area']
    a,b=np.meshgrid(np.linspace(.01,.67,56),np.linspace(.01,.32,34))
    basis=np.stack([a,b],0)[...,None]*np.ones(3)
    x=np.linspace(-20,10,1200)
    def show(x):return x/(x+.4)
    curve=np.stack((x,show(np.exp2(x))))
    target=(basis[0]*.28+basis[1]*1.70)
    q=lighting.solve(groups,basis,basis.sum(0),show((a+b)),curve,show(target))
    actual=np.array(q['gain'])*2**q['exposure']
    assert actual==pytest.approx([.28,1.70],abs=.055)
    assert q['estimated_error']<q['exposure_only_error']*.20
    q.update(signature=lighting.signature(before))
    st.plan['photometry_fit']=q
    lighting.apply(before,q)
    assert arrange(st.plan,st.modules)==before
    with pytest.raises(ValueError):lighting.apply(before,q)
    st.plan['camera']['hfov']+=2.
    with pytest.raises(ValueError):arrange(st.plan,st.modules)

def test_display_meter_roundtrip():
    from forma.lighting import response_curve,read_pixels
    a=np.arange(16*24*3,dtype='f').reshape((16,24,3))
    assert read_pixels(a).shape==(4,6,3)
    x=np.linspace(-20.,10.,30000)
    y=np.exp2(x)/(1+np.exp2(x))
    curve=response_curve(np.stack((x,y),axis=1))
    assert np.interp(0,*curve)==pytest.approx(.5,abs=.005)
    assert np.all(np.diff(curve[1])>=0)

def test_supported_by_moving_parent(tmp_path):
    mod=dict(id='motion',mode='mixed',origin=[2.,2.,.2],yaw_deg=0.)
    src="""a=fixed('rail')
box(a,(0,0,.38),(.52,.05,.04),'#888888')
q=slide(a,'panel',(0,0,.25),'X',(0,.35),mass=1)
box(q,(0,0,0),(.4,.2,.02),'#777777')
p=body('leaf',(0,0,.26),mass=.1,support=q)
box(p,(0,0,.02),(.06,.06,.04),'#333333')"""
    data=execute(Job(tmp_path),mod,src,[4.,4.,3.],tmp_path/'motion')
    sc=build(dict(room=[4,4,3],camera={},palette=[],modules=[mod]),{'motion':data})
    assert sc['placement_log'][0]['support']=='motion_panel'
    assert by_id(sc)['motion_leaf']['p'][2]==pytest.approx(.46042)

def test_merge_physical_and_visual_requests_before_compile(tmp_path,monkeypatch):
    import shutil
    st=build_example(Job(tmp_path))
    dest=tmp_path/'failed';sc=st.scene(dest)
    shutil.copyfile(st.photo,dest/'reference.png')
    paid={}
    def patch(k,task,extra=(),full=False):
        assert full==bool(extra)
        assert k not in paid
        paid[k]=(task,extra)
    monkeypatch.setattr(st,'patch',patch)
    st.deferred={}
    st.address(sc,[dict(kind='DRAG',id='bench_rail',attempts=[]),
                   dict(kind='DRAG',id='unseen_main',attempts=[])])
    assert not paid
    review=dict(passed=False,change_exposure=False,change_camera=False,palette_edits=[],
                moves=[],findings=[dict(module='bench',severity='major',evidence='shape')])
    st.tune(review,dest,sc,False)
    assert set(paid)=={'bench','unseen'} and st.deferred is None
    assert 'shape' in paid['bench'][0] and 'DRAG' in paid['bench'][0]
    assert len(paid['bench'][1])==2 and not paid['unseen'][1]

def test_predictive_support_and_camera_scale(tmp_path):
    from forma.drafting import forecast,image_ruler
    import copy
    st=build_example(Job(tmp_path))
    sc=st.scene(tmp_path/'candidate')
    m=st.module('bench')
    xy,*delta=image_ruler(st.plan,m)
    assert delta[0][0]>0 and delta[2][1]<0 and max(abs(v) for v in xy)<1500
    # A thin protrusion is still just above the floor initially.
    body=by_id(sc)['bench_main']
    o=body['vis'][0]
    o['c'][2]-=.00019
    before=copy.deepcopy(sc)
    report=forecast(sc,tmp_path)
    assert sc==before
    assert not report['passed']
    assert any('bench_main' in [r['a'],r['b']] and r.get('trial')=='closing support gap' for r in report['initial'])

def test_fold_sampling_and_envelopes():
    from forma.geometry import arc_samples,cushion
    a=arc_samples(.27,44,False)
    assert len(a)==177 and np.diff(a).min()>0 and a[0]==0 and a[-1]==2*math.pi
    for style in ('mattress','pillow','puffed','back','bolster'):
        size=np.array([.59,.35,.145])
        result=cushion(size,style,.37)
        for v,f,u,n in result:
            assert np.all(abs(v)<=size/2+.000001)
            assert np.isfinite(n).all() and np.isfinite(u).all()
            assert len(f)>1000
        assert not np.array_equal(result[0][0],cushion(size,style,2.)[0][0])
        assert np.array_equal(result[0][0],cushion(size,style,.37)[0][0])

def test_different_luminous_surfaces_have_independent_metering():
    from forma import lighting
    sc=dict(lights=[],palette=[dict(name=k,kind=k.split('_')[0]) for k in
            ('light_small','light_bright','sheer_woven','sheer_thin','screen_tv')])
    groups=lighting.partition(sc)
    assert [g['names'] for g in groups]==[[],['light_small'],['light_bright'],['sheer_woven'],['sheer_thin'],['screen_tv']]
    # One strip is bright in a dark image. Other emitters require less power.
    x=np.linspace(-30.,20.,2000)
    tone=lambda a:a/(1+a)
    curve=np.stack((x,tone(np.exp2(x))))
    basis=np.zeros((6,30,60,3))
    basis[0]=.15
    for i in range(1,6):basis[i,:,i*10:i*10+10]=.48
    ref=np.einsum('i,ihwc->hwc',[.4,.25,12.,.75,1.1,.48],basis)
    fit=lighting.solve(groups,basis,basis.sum(0),tone(basis.sum(0).mean(-1)),curve,tone(ref))
    assert fit['gain'][2]>15*fit['gain'][1]
    assert fit['estimated_error']<.40*fit['exposure_only_error']

def test_flat_support_return_and_order_independence(tmp_path):
    from forma.drafting import shell_diagnosis,thin_floor_edges
    st=build_example(Job(tmp_path))
    sc=st.scene(tmp_path/'trial')
    b=by_id(sc)
    sh=b['shell_studio'];item=b['bench_main']
    ref=sh['vis'][0]
    sh['vis'].append(dict(ref,c=[1.9,2.,.00009],s=[3.8,.003,.00018],mat='floorInlay'))
    task=dict(kind='MESH',a=item['id'],b=sh['id'],point=[1.9,2.,.00005],
              surface_a='box',surface_b='floorInlay',trial='closing support gap')
    assert len(thin_floor_edges(sh))==1
    assert 'Raised floor finish' in shell_diagnosis(sh,item,dict(task,surface_a='floorInlay'))
    assert not shell_diagnosis(item,sh,dict(task,surface_b=ref['mat']))
    st.deferred={}
    st.address(sc,[task])
    assert set(st.deferred)=={'shell'} and 'floorInlay' in st.deferred['shell']
    assert 'Raised floor finish' in st.deferred['shell']
    st.deferred={}
    miss=dict(task,surface_b=ref['mat'])
    st.address(sc,[miss])
    assert set(st.deferred)=={'bench'}

def test_smooth_sweep_lifts_cleanly_off_contact_plane():
    from forma.geometry import swept
    pts=[[0,0,.004],[.13,.025,.004],[.17,.08,.004],[.22,.12,.145],[.235,.1,.26]]
    v,_,_,n=swept(pts,.004,smooth=True)
    np.testing.assert_allclose(np.linalg.norm(n,axis=1),1.,atol=1e-6)
    assert v[:,2].min()>=-1e-8
    assert len(v)>len(pts)*11
