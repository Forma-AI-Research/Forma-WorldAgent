"""Regression checks for ambiguous lines, layered rooms and projected support planes."""
from copy import deepcopy

import numpy as np

from forma import fitting, spatial
from forma.optics import project


def test_vertical_only_prior_does_not_replace_yaw_or_fov():
    c=dict(yaw_deg=4,down_deg=8,hfov=58,roll_deg=1)
    cv=dict(camera=dict(c,yaw_deg=-88,hfov=92,roll_deg=.3),axis_support=[1,25,48],support=74)
    assert fitting.upright(cv,c)==(.3,1.25)
    assert fitting.align(c,cv)==c
    assert fitting.upright({},c)[0]==1


def test_partial_wall_keeps_depth_after_review():
    front=dict(id='near',origin=[1,2.8,0],size=[1,.4,.6],wall='back',ground=True,wall_gap=.02)
    rear=dict(front,id='far',origin=[3,6.78,0])
    plan=dict(modules=[{},front,rear],room=[4,7,3])
    fitting.separate_partitions(plan)
    spatial.interpret(plan,dict(bindings=[dict(id='near',side='back',kind='against',host='',face='flat')]))
    spatial.bind(plan)
    assert front['wall']=='free' and front['origin'][1]==2.8
    assert rear['wall']=='back' and rear['origin'][1]==6.78


def test_reject_clipped_or_mismatched_surface():
    rec=dict(surface='circle',surface_box=[.2,.3,.8,.5],box=[.2,.3,.8,.9],ground=True,size=[1,1,.8])
    assert fitting.surface(rec)['box']==[200,300,800,500]
    assert fitting.surface(dict(rec,surface_box=[0,300,800,460])) is None
    assert fitting.surface(dict(rec,size=[1,.4,.6])) is None
    assert fitting.surface(dict(rec,surface_box=[200,600,800,790])) is None
    assert fitting.surface(dict(rec,ground=False)) is None


def test_recover_elevation_from_round_surface():
    c=dict(p=[2,.5,1.44],yaw_deg=0,down_deg=18.,roll_deg=0,hfov=60)
    m=dict(id='round',ground=True,surface=dict(kind='circle'),origin=[2,2.5,0],
           size=[1.2,1.2,.74],yaw_deg=0,wall='free',profile='irregular')
    def bounds(camera,m):
        pts=fitting.footprint(m)*m['size']+m['origin']
        uv,_=project(camera,pts,[1000,1000/1.5])
        uv[:,1]*=1.5
        return np.r_[uv.min(0),uv.max(0)]
    goal=bounds(c,m)
    m['surface']['box']=goal.tolist()
    m['box']=[*goal[:3],935]
    guessed=dict(c,p=[2,.5,1.02],down_deg=10.)
    plan=dict(camera=guessed,room=[4,5,3],modules=[{},deepcopy(m)])
    fit=fitting.layout(plan,{},1.5)
    actual=bounds(plan['camera'],plan['modules'][1])
    assert fit['surfaces']==1 and abs(actual-goal).mean()<8
    assert plan['camera']['p'][2]>1.2
    assert abs(plan['camera']['roll_deg'])<1
