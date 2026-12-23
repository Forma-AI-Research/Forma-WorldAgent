"""Local registration, support, material and metering tests on synthetic data."""
from pathlib import Path
import numpy as np
import cv2
import pytest
from forma import structure,visibility,field_control,lighting,clearance
from forma.surfaces import field
from forma.optics import project
from forma.adaptive import rank_visual

def mat(**kwargs):
    return dict(dict(name='finish',kind='seamed',roughness=.49,scale=1.36,metallic=0.,color='#B5A597'),**kwargs)

def test_no_pattern_swimming_when_a_finish_changes():
    a=field(mat(),192);b=field(mat(color='#948591'),192)
    assert np.array_equal(a['normal'],b['normal'])
    assert np.array_equal(a['rough'],b['rough'])
    shade=a['color'].mean(axis=-1)
    enhanced=field(mat(detail_gain=1.5),192)['color'].mean(axis=-1)
    assert np.std(enhanced[:,5:-5])>1.28*np.std(shade[:,5:-5])
    joint=field(mat(seam_gain=1.4),192)['color'].mean(axis=-1)
    assert joint[:,0].mean()<shade[:,0].mean()
    assert np.allclose(joint[:,6:-6],shade[:,6:-6])

def test_tone_and_texture_correct_only_reliable_measurements():
    weak=dict(median_rgb=[145,155,160],luma10_50_90=[120,151,164],fine50_95=[.33,1.62],edge_pct=.6)
    rich=dict(median_rgb=[156,161,171],luma10_50_90=[139,160,181],fine50_95=[.78,4.45],edge_pct=4.2)
    row=dict(source=rich,render=weak,frame_pct=18,joint=dict(axis=0,offset_m=1.12))
    m=mat()
    d=field_control.settings(m,'floor',row)
    assert d['detail_gain']>1. and d['seam_gain']>1. and d['registered_seam']==row['joint']
    assert int(d['color'][1:3],16)>int(m['color'][1:3],16)
    assert field_control.settings(m,'floor',dict(row,frame_pct=.1))=={'kind':'seamed'}
    assert 'registered_seam' not in field_control.settings(mat(kind='resilient'),'floor',row)
    assert 'color' not in field_control.settings(m,'walls',dict(row,render=dict(weak,luma10_50_90=[27,144,201])))
    assert field_control.settings(m,'floor',dict(row,source=weak,render=rich))['detail_gain']<1.

def test_joint_orientation_and_phase_from_camera():
    w,h=1152,864
    cam=dict(p=[2.5,.35,1.6],yaw_deg=9.,down_deg=28.,roll_deg=0.,hfov=82.)
    sc=dict(camera=cam,room=[5.,6.,3.],aspect=w/h)
    source=np.full((h,w,3),180,np.uint8)
    mask=np.ones((h,w),bool)
    assert field_control.sheet_joint(source,mask,sc) is None
    for start,end in [(1.,2.04),(2.52,3.75),(3.96,4.45)]:
        uv,_=project(cam,np.array([[start,2.7,0],[end,2.7,0]]),(w,h))
        a,b=np.rint(uv).astype(int)
        cv2.line(source,tuple(a),tuple(b),(148,)*3,2,cv2.LINE_AA)
    line=field_control.sheet_joint(source,mask,sc)
    assert line['axis']==1 and abs(line['offset_m']-2.7)<.045
    assert field_control.sheet_joint(source,mask&False,sc) is None

def test_rectangular_corridor_matches_brute_force():
    rng=np.random.default_rng(9031)
    for _ in range(30):
        m=rng.random((7,6))<.8
        area,i,j,k,l=structure.clear_rect(m)
        assert area==(k-i)*(l-j) and m[j:l,i:k].all()
        assert area==max((b-a)*(y-x) for a in range(7) for b in range(a,8)
                         for x in range(6) for y in range(x,7) if m[a:b,x:y].all())

def test_real_pixels_needed_for_edge_visibility():
    who=np.zeros((80,96),int)
    bodies=[dict(id='group_face',module='group',root='group_face')]
    modules=[dict(id='group',box=[0,30,50,500],primary=['face'])]
    first=visibility.visibility(who,{'group_face':2},bodies,modules)
    assert first['group']['primary']['pixels']==0
    who[3:20,:5]=2
    next_=visibility.visibility(who,{'group_face':2},bodies,modules)
    assert next_['group']['primary']['pixels']==85
    assert next_['group']['primary']['visible'][0]==0

def test_projected_com_outside_bottom_contact():
    r=np.eye(3).tolist()
    b=dict(id='object',root='object',support='floor',joint=None,R=r,mass=.15,
           com=[0.,0.,.018],shapes=[dict(R=r,c=[0,0,.02],s=[.10,.07,.02]),
                                   dict(R=r,c=[.041,0,.005],s=[.012,.02,.01])])
    assert clearance.balance_check(dict(bodies=[b]))[0]['outside_support_mm']==pytest.approx(35.)
    b['shapes'].append(dict(R=r,c=[-.041,0,.005],s=[.012,.02,.01]))
    assert not clearance.balance_check(dict(bodies=[b]))

def test_clusters_preserve_sources_with_independent_directions():
    lamps=[dict(name='spot'+str(i),p=[1+.07*i,2.,2.9],target=[1+.07*i,2.,0.],
                color=[1.,.95,.91],size=[.3,.15],power=20) for i in range(8)]
    lamps.append(dict(lamps[-1],name='oblique',target=[1.,0.,2.9]))
    groups=lighting.area_groups(lamps,[6.,5.,3.],3)
    assert ['oblique'] in groups and len(groups)==3
    assert sorted(sum(groups,[]))==sorted(x['name'] for x in lamps)
    assert groups==lighting.area_groups(lamps,[6.,5.,3.],3)

def test_coverage_and_field_quality_select_best():
    v=dict(mean=85.,field_mean=78.,fields={'a':dict(visible=True,score=71)},below_target=['a'])
    assert rank_visual(dict(v,field_mean=83.))>rank_visual(v)
    assert rank_visual(v)>rank_visual(dict(v,mean=94.,complete=False,missing=[{}]))
    finding=dict(module='kit',severity='major')
    assert rank_visual(dict(v,findings=[finding],mean=86.))>rank_visual(dict(v,findings=[finding,finding]))
