"""Conservative cross-render calibration and registration on synthetic geometry."""
import copy
import numpy as np
import pytest
from forma import rtx_transfer as meter
from forma.common import dump,sha
from forma.emitter_registration import propose,apply,spin
from forma.optics import project

def exposure_reference():
    yy,xx=np.mgrid[:34,:55]
    return np.dstack((xx+yy+68,70+xx+yy,78+xx+yy)).astype(float)

@pytest.mark.parametrize('ratio',[.5,1.,2.,3.5,4.])
def test_measured_energy_interpolation(ratio):
    ref=exposure_reference()
    views={k:np.clip(ref*(k/ratio)**.5,0.,255.) for k in (.5,1.,2.,4.,8.)}
    r=meter.estimate(ref,views)
    assert r['scale']==pytest.approx(ratio,rel=.06)
    assert r['expected']<=r['baseline']
    if ratio!=1:assert r['expected']<r['baseline']*.3

def test_meter_requires_monotone_real_frames():
    ref=exposure_reference();levels=[.5,1.,2.,4.,8.]
    bad={k:ref*.5 for k in levels}
    assert meter.estimate(ref,bad)['scale']==1.
    bad[.5]=ref.copy()
    assert meter.estimate(ref,bad)['scale']==1.
    del bad[.5]
    with pytest.raises(ValueError):meter.estimate(ref,bad)

def test_scale_bound_to_final_scene(tmp_path):
    sc=dict(rtx_factor=83.,lights=[dict(power=7.)])
    dump(tmp_path/'scene.json',sc);dump(tmp_path/'meshes.json',[])
    assert meter.transfer(sc,tmp_path)==sc
    data=dict(scale=2.,scene=sha(tmp_path/'scene.json'),mesh_index=sha(tmp_path/'meshes.json'))
    dump(tmp_path/'rtx_transfer.json',data)
    applied=meter.transfer(sc,tmp_path)
    assert applied['rtx_factor']==166. and sc['rtx_factor']==83. and sc['lights']==applied['lights']
    for value in (0.,.4,8.1):
        dump(tmp_path/'rtx_transfer.json',dict(data,scale=value))
        with pytest.raises(ValueError):meter.transfer(sc,tmp_path)
    dump(tmp_path/'rtx_transfer.json',data)
    dump(tmp_path/'meshes.json',[{}])
    with pytest.raises(ValueError):meter.transfer(sc,tmp_path)

def fixture(angle=0.):
    I=np.eye(3).tolist()
    def box(x,y,z,a,b,d,mat='coat'):
        return dict(t='box',mat=mat,c=[x,y,z],s=[a,b,d],R=I,r=0.,grain='auto',smooth=True)
    center=np.array([3.,4.5,2.85]);p=center-[1.2,0.,0.]
    a=box(*center,2.4,.1,.025,'beam')
    hood=box(3.,4.5,2.895,2.42,.12,.061)
    stem=box(3.,4.5,3.26,.014,.014,.682)
    surface=box(3.,4.,3.65,6.,8.,.1)
    collision=lambda x:{v:x[v]for v in ['c','s','R']}
    b=dict(id='overhead',root='overhead',module='shell',mass=0.,joint=None,p=[0.,0.,0.],R=I,
           vis=[surface,stem,hood,a],shapes=[collision(surface),collision(hood)])
    cam=dict(p=[1.,.25,1.55],yaw_deg=18.,down_deg=0.,roll_deg=0.,hfov=80.)
    palette=[dict(kind='light',name='beam',scale=.25),dict(kind='plastic',name='coat',scale=.35)]
    sc=dict(room=[6.,8.,3.6],aspect=1.4,bodies=[b],camera=cam,palette=palette,
        lights=[dict(name='fixture',p=[3.,4.5,2.82],target=[3.,4.5,.3]),dict(name='other',p=[.4,.5,1.6],target=[1.,1.,0.])])
    def observed(theta):
        wh=np.array([1.,1/1.4])
        endpoints=project(cam,np.stack([p,p+spin(theta)@[2.4,0.,0.]]),wh)[0]
        return dict(endpoints=(endpoints*1000/wh).tolist())
    return sc,dict(photo=[observed(angle)],render=[observed(0.)])

@pytest.mark.parametrize('angle',[3.5,-4.,5.5])
def test_register_only_an_unambiguous_fixed_assembly(angle):
    sc,obs=fixture(angle)
    prior=copy.deepcopy(sc)
    fit=propose(sc,obs)
    assert fit and fit['deg']==pytest.approx(angle,abs=.5)
    assert fit['group']==dict(shapes=[1],vis=[1,2,3],lights=[0])
    assert set(fit['final_neighbours'])<=set(fit['initial_neighbours'])
    moved=apply(sc,fit)
    assert sc==prior
    a,b=sc['bodies'][0],moved['bodies'][0]
    assert b['vis'][0]==a['vis'][0] and b['shapes'][0]==a['shapes'][0]
    for field in ('R','s','c'):assert b['vis'][2][field]==b['shapes'][1][field]
    assert moved['lights'][1]==sc['lights'][1] and moved['lights'][0]!=sc['lights'][0]
    assert np.allclose(b['vis'][1]['c'][:2],moved['lights'][0]['p'][:2])
    assert apply(moved,fit) is moved
    for change in ['camera','body','light']:
        new=copy.deepcopy(sc)
        if change=='camera':new['camera']['roll_deg']+=1
        elif change=='body':new['bodies'][0]['vis'][2]['c'][0]+=.1
        else:new['lights'][0]['name']='changed'
        assert apply(new,fit) is new

@pytest.mark.parametrize('case',['low','duplicate','unchanged','missing','far','joint','no_contact','not_hung','obstacle'])
def test_decline_ambiguous_or_colliding_lights(case):
    sc,obs=fixture(4. if case!='unchanged' else 0.)
    body=sc['bodies'][0]
    if case=='duplicate':obs['photo']*=2
    elif case=='missing':obs['photo']=[]
    elif case=='low':body['vis'][3]['c'][2]=1.1
    elif case=='far':obs['photo'][0]['endpoints'][0][1]+=140
    elif case=='joint':body['joint']=dict(type='hinge')
    elif case=='no_contact':body['shapes']=body['shapes'][:1]
    elif case=='not_hung':body['vis'].pop(1)
    elif case=='obstacle':
        body['vis'].append(dict(body['vis'][0],s=[.05,.06,.24],c=[4.1,4.66,2.9]))
    assert propose(sc,obs) is None

def test_clipped_core_and_diffuse_gradient_are_different():
    from forma.light_observation import core_profile
    image=np.full((300,540,3),49.,'f')
    image[120:127,27:470]=255.
    item=dict(endpoints=[[50.,411.],[870.,411.]])
    profile=core_profile(image,item)
    assert profile['samples']>50 and 10.<profile['core_per_mille']<14.
    image[120:127,27:470]=238.
    assert core_profile(image,item) is None
    image[121:124,27:470]=255.
    image[124:143,27:470]=247.
    assert core_profile(image,item) is None

def test_emission_fit_preserves_mating_and_body():
    sc,obs=fixture(3.5)
    obs['photo'][0].update(samples=58,core_per_mille=4.1)
    obs['render'][0].update(samples=60,core_per_mille=6.7)
    fit=propose(sc,obs)
    assert .55<fit['diffuser_scale']<.85
    fixture_body=apply(sc,fit)['bodies'][0]
    new=fixture_body['vis'][-1];old=sc['bodies'][0]['vis'][-1]
    assert new['s'][0]==old['s'][0] and new['s'][1]<old['s'][1]
    assert new['c'][2]+new['s'][2]/2==pytest.approx(old['c'][2]+old['s'][2]/2)
    assert fixture_body['shapes'][1]['s']==sc['bodies'][0]['shapes'][1]['s']
    obs['photo'][0].update(samples=3)
    assert propose(sc,obs)['diffuser_scale']==1.

def test_observed_glow_only_on_new_geometry():
    from forma.light_observation import dispersed_after_resize as adjust
    pair=dict(match=dict(photo=dict(surround_falloff_8bit=62.),render=dict(surround_falloff_8bit=36.)),
              diffuser_scale=.6)
    assert adjust(.23,None)==.23
    assert adjust(.23,pair)==pytest.approx(.23/.6,abs=1.e-5)
    assert adjust(.37,pair)==.55
    pair['match']['render']['surround_falloff_8bit']=74.
    assert adjust(.23,pair)==.23
