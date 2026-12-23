"""Local tests of evidence transformations. No stored scene or service."""
from types import SimpleNamespace
from threading import Event
import numpy as np
import pytest
from forma import fitting
from forma.common import sha
from forma.adaptive import Pipeline
from forma.clearance import projected_parts
from forma.light_observation import overhead_band,halo_gain,luminous_strokes

def test_full_image_measurements_use_independent_units():
    data=[dict(pixel=[.642,.235],xyz=[0,1,1]),dict(pixel=[7,560],xyz=[1,0,1])]
    assert fitting.image_marks(data)==[dict(pixel=[642.,235.],xyz=[0,1,1]),data[1]]
    assert data[0]['pixel']==[.642,.235]
    assert fitting.box_clip([.25,.37,.8,.91])==[250.,370.,800.,910.]
    assert fitting.box_clip([220.,30.,880.,63.])==[220.,30.,880.,63.]
    assert fitting.image_units([0,1])==[0,1]

def test_multiple_matching_upper_finishes_support_a_lower_zone():
    I=np.eye(3).tolist()
    def piece(c,s,m):return dict(c=c,s=s,t='box',R=I,mat=m)
    sides=[piece([2.,2.,4.05],[4,4,.1],'outer')]
    scene=dict(room=[4.,4.,4.],camera={'p':[1.8,1.7,1.]},
               bodies=[dict(module='shell',mass=0.,p=[0,0,0],R=I,vis=sides)])
    for x in (-.05,4.05):
        assert overhead_band(scene) is None
        sides.append(piece([x,2,3.5],[.1,4,1.],'outer'))
        sides.append(piece([x,2,1.5],[.1,4,3.],'inner'))
    assert overhead_band(scene)==pytest.approx(3.)
    sides[-1]['mat']='outer'
    assert overhead_band(scene) is None

def test_ridge_detection_rejects_bright_surfaces():
    white=np.full((320,520,3),245,np.uint8)
    assert not luminous_strokes(white)
    sharp=np.full_like(white,20);sharp[151:156,111:432]=255
    result=luminous_strokes(sharp)
    assert len(result)==1 and result[0]['surround_falloff_8bit']==0
    xs=np.array(result[0]['endpoints'])[:,0]
    assert np.allclose(xs,[216,827],atol=6)
    for k in ('floor','overhead'):
        assert not halo_gain({k:dict(highlight_strokes=dict(photo=result,render=result))})

def test_scatter_needs_two_spatially_consistent_observations():
    def make(a,b,g):return dict(endpoints=[a,b],surround_falloff_8bit=g)
    def compare(a,b,initial=0.):
        return halo_gain({'overhead':dict(highlight_strokes=dict(photo=a,render=b))},initial)
    s=make([300,150],[540,250],76.)
    assert compare([s],[])==0
    assert compare([s],[make([650,275],[777,299],0.)])==0
    assert compare([s],[make([305,152],[305,392],0.)])==0
    assert .03<compare([s],[make([540,250],[300,150],8.)])<=.3
    assert compare([s],[make([301,151],[540,250],109.)],.18)<.18

def test_named_branch_landmarks_are_projected_separately():
    I=np.eye(3).tolist()
    near=dict(t='box',piece='near',c=[-.3,0.,0.],R=I,s=[.1,.1,.64])
    far=dict(near,piece='far',c=[.3,.16,0.])
    b=dict(root='u_free',id='u_free',R=I,p=[0,2.,1.1],vis=[near,far])
    m=dict(id='u',structures=[dict(parent='free',name=k) for k in ('near','far')])
    c=dict(p=[0.,0.,1.1],yaw_deg=0.,roll_deg=0.,down_deg=0.,hfov=75.)
    result=dict(projected_parts({'bodies':[b]},m,c,1.333))
    assert len(result)==2 and result['near'][2]<result['far'][0]
    assert result['near'][-3]<result['near'][-1]

def test_movie_is_not_a_stage():
    from forma.adaptive import STAGES,CHECKS
    assert 'film' not in STAGES and 'film' not in CHECKS
    assert STAGES[-1]=='migration' and not hasattr(Pipeline,'transfer')
def test_repeated_mesh_pose_is_exactly_keyed(tmp_path):
    from forma.contacts import Boxes,Surfaces
    from forma.common import dump
    I=np.eye(3).tolist()
    b=dict(id='one',p=[0.,0.,0.],R=I,mass=1.,shapes=[],joint=None)
    entities=Boxes(dict(bodies=[b,dict(b,id='two')]))
    dump(tmp_path/'meshes.json',[dict(key='a',body='one',mat='green'),dict(key='b',body='two',mat='blue')])
    f=np.array([[0,1,2]],dtype=int)
    np.savez(tmp_path/'meshes.npz',av=np.array([[-1.,0.,0.],[1.,0.,0.],[0.,2.,0.]]),
             bv=np.array([[0.,1.,-1.],[0.,1.,1.],[0.,-.25,1.]]),af=f,bf=f)
    index=Surfaces(entities,tmp_path)
    state=entities.poses.copy()
    first=index.pairs(state,entities.dynamic)
    assert first and first[0]['surface_a']=='green'
    first[0]['point'][0]=1.e6
    again=index.pairs(state,entities.dynamic)
    assert abs(again[0]['point'][0])<3 and index.exact_hits==1
    state[1,0]+=1.e-12
    index.pairs(state,entities.dynamic)
    assert index.exact_hits==1 and index.exact_queries==3
    state[1,0]+=5.
    assert index.pairs(state,entities.dynamic)==[]
