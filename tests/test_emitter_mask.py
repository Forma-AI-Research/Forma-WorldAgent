import numpy as np
import pytest
from forma import light_observation as light

def sample(z=2.7,kind='light',module='shell',rotation=None):
    I=np.eye(3)
    panel=dict(mat='inner',t='box',s=[1.4,.08,.02],c=[.7,0,z],
               R=I.tolist() if rotation is None else rotation)
    body=dict(module=module,p=[1.4,1.7,0.],R=[[0,-1,0],[1,0,0],[0,0,1]],vis=[panel])
    return dict(bodies=[body],palette=[dict(name='inner',kind=kind)],room=[4.,5.,3.45],camera={'p':[1,1,1.55]})

def test_only_projected_luminaire_and_aligned_recess():
    points=np.asarray([[1.4,2.4,2.69],[1.5,2.4,2.69],[1.4,2.4,2.1],
                       [1.4,4.1,2.7],[1.41,2.4,2.7],[1.39,1.9,2.7]])
    snapshot=points.copy()
    mask=light.overhead_emitters(sample(),points,[.6,.7,.7,.7,.006,.9],.1)
    assert mask.tolist()==[True,False,False,False,False,True]
    assert np.array_equal(points,snapshot)

@pytest.mark.parametrize('values',[dict(kind='glass'),dict(module='box'),dict(z=1.3),
    dict(rotation=[[0,0,1],[0,1,0],[-1,0,0]])])
def test_emission_needs_fixture_on_ceiling(values):
    assert not light.overhead_emitters(sample(**values),np.array([[1.4,2.4,values.get('z',2.7)]]),[.3]).any()

def test_near_line_geometry_tolerates_single_occluder(monkeypatch):
    image=np.zeros((600,700,3),'uint8')
    mask=np.zeros(image.shape[:2],bool)
    mask[180:185,60:650]=True;mask[170:200,315:390]=False
    bright=dict(endpoints=[[100,300],[900,300]])
    unrelated=dict(endpoints=[[50,610],[900,610]])
    monkeypatch.setattr(light,'luminous_strokes',lambda pic:[bright,unrelated])
    assert light.strokes_in_zone(image,mask)==[bright]
    assert not light.strokes_in_zone(image,~np.ones_like(mask))
