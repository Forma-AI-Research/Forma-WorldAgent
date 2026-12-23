"""Known transforms, zero-force and saturation cases for automatic rest diagnosis."""
import copy,math
from types import SimpleNamespace
import pytest
import numpy as np
from scipy.spatial.transform import Rotation
from forma.stability import apply,propose,attribution,bound
from forma.controller import Controller,Hold
from forma.common import Job

def parts():
    base=dict(id='platform',mass=1.,root='platform',R=np.eye(3).tolist(),p=[0,0,0],joint=None)
    hinge=dict(base,id='axis',p=[0,0,.7],joint=dict(type='hinge',axis=[0.,0.,1.],parent='platform',test='response',
               low=-80,high=90,spring=9.,damp=.8))
    tip=dict(base,id='tip',p=[.42,0,.7],joint=dict(type='slide',axis=[1.,0.,0.],parent='axis',test='stroke',
               low=0,high=.04,spring=1,damp=.15,pivot=[.42,0.,0.]))
    return {'bodies':[base,hinge,tip]}

def sag(tmp_path):
    sc=parts();axis=Rotation.from_euler('z',-.5,degrees=True)
    delta=axis.apply([.42,0,0]);xy=delta+[0,0,.7]
    trace=np.array([[[0.,0.,0.,0.,0.,0.,1.],[0.,0.,.7,*axis.as_quat()],[*xy,*axis.as_quat()]]]*240)
    f=tmp_path/'measured.npz'
    np.savez(f,pose=trace,names=['platform','axis','tip'])
    mm=float(1000*np.linalg.norm(xy-[.42,0,.7]))
    report=attribution(sc,f,[dict(kind='REST',id='tip',mm_step=18,mm=mm)])
    return sc,report

def test_correct_joint_not_endpoint(tmp_path):
    sc,report=sag(tmp_path)
    t=propose(sc,report)
    assert list(t)==['axis'] and t['axis']['degrees']==pytest.approx(.4)
    assert t['axis']['attributed_mm']==pytest.approx(report[0]['total_mm'],abs=.00001)
    after=apply(dict(spring_neutrals=t),copy.deepcopy(sc))
    assert after['bodies'][1]['joint'].pop('neutral_deg')==.4
    assert after==sc
    assert not propose(sc,report,['axis'])

def test_fingerprint_and_limits(tmp_path):
    sc,report=sag(tmp_path)
    t=propose(sc,report);plan=dict(spring_neutrals=t)
    t['axis']['degrees']=90
    with pytest.raises(ValueError):apply(plan,sc)
    sc['bodies'][2]['mass']=.07
    assert 'neutral_deg' not in apply(plan,sc)['bodies'][1]['joint']

def test_protect_free_motion_and_avoid_unstable_samples(tmp_path):
    sc,report=sag(tmp_path)
    h=sc['bodies'][1]
    for prop,value in (('test','stroke'),('spring',0),('high',0),('low',0)):
        z=copy.deepcopy(h);z['joint'][prop]=value
        assert bound(z)==0
    report[0]['components'][1]['tail_range']=.8
    assert not propose(sc,report)
    h['joint']['spring']=1.e5
    assert math.radians(bound(h))*1.e5<=.7*h['mass']*24+1.e-6

def test_per_stage_policy_has_no_shared_visual_pool():
    from pathlib import Path
    import json
    policy=json.loads((Path(__file__).resolve().parents[1]/'policy.json').read_text())
    assert policy['review_limits']['draft']>1 and policy['review_limits']['final']>1
    assert 'visual_rounds' not in policy

def test_protruding_tabs_in_local_coordinates():
    from forma.assembly import cover_soft_details
    basis=Rotation.from_euler('z',45,degrees=True).as_matrix()
    box=dict(c=[0,0,.09],s=[.52,.24,.18],R=basis.tolist())
    tab=dict(t='box',c=(basis@[.265,0.,0.]+box['c']).tolist(),s=[.024,.025,.003],R=box['R'])
    b=dict(mass=1.,shapes=[box],vis=[dict(t='soft',**box),tab])
    original=copy.deepcopy(b)
    cover_soft_details(b)
    assert b['vis']==original['vis'] and box==original['shapes'][0]
    assert b['shapes'][0]['s'][0]==pytest.approx(.537)
    mid=np.dot(basis.T,np.array(b['shapes'][0]['c'])-box['c'])
    assert mid[0]==pytest.approx(.0085)
    unchanged=copy.deepcopy(b);cover_soft_details(b)
    assert unchanged==b
    fixed=dict(original,mass=0.)
    cover_soft_details(fixed)
    assert 'soft_detail_coverage' not in fixed

def test_demo_covers_complementary_joint_families():
    import numpy as np
    from forma.dynamics import configure
    base=dict(id='base',R=np.eye(3).tolist(),mass=10.,joint=None,vis=[],shapes=[dict(c=[0,0,.1],s=[.7,.5,.2])])
    items=[base]
    for i in range(8):
        items.append(dict(base,id='front'+str(i),module='bank'+str(i),
            joint=dict(type='hinge',test='stroke',parent='base',axis=[0,0,1],low=0,high=95)))
    for key,axis in [('extend',[0,1,0]),('lift',[0,0,1])]:
        items.append(dict(base,id=key,module='work',shapes=[dict(c=[0,.1,0],s=[.3,.23,.1])],
            joint=dict(type='slide',test='stroke',parent='base',axis=axis,low=0,high=.18)))
    shots=configure(dict(bodies=items))['shots']
    assert {'extend','lift'}<={q['id'] for q in shots}
    assert len(shots)==len({q['id'] for q in shots})==7 and sum(q['frames'] for q in shots)==900
