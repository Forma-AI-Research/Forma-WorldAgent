import json,math,os,sys,io
import numpy as np
from pathlib import Path
import pytest
from forma.common import Job,BASE,HERE,read,dump,sha
from forma.assembly import build,execute,summary
from forma.workshop import enforce,apply,arrange,MANUAL
from forma.optics import orbit,basis,focal,fit,project,guide
from forma.geometry import rounded,cylinder,cushion,torus
from forma.contacts import inspect,Boxes
from forma.dynamics import protocol
from forma.publish import verify_chain
from forma.planning import ingest

def spec():
    shell=dict(id='arch',mode='shell',origin=[0,0,0],yaw_deg=0,min_hinges=0,min_slides=0,min_strokes=0,min_free=0)
    case=dict(id='fixture',mode='movable',origin=[2,2,0],yaw_deg=0,min_hinges=1,min_slides=1,min_strokes=2,min_free=1)
    return dict(room=[4.,4.,3.],camera=orbit([2,2,1],[.1,-1.9,.55]),exposure=0.,aspect=1.33,views=[],
                 palette=[],modules=[shell,case])
def fixture(tmp_path):
    j=Job(tmp_path);plan=spec();s,c=plan['modules']
    data=execute(j,s,"x=fixed('shell')\nbox(x,(2,2,-.06),(4,4,.12),'#454545')\narea('a',(1,1,2),(2,2,1),26,1)",plan['room'],tmp_path/'a')
    doors=execute(j,c,"""x=body('case',mass=28.)
for z in (.009,.791):box(x,(0,.013,z),(1.2,.504,.018),'#996644')
for pos in (-.591,0,.591):box(x,(pos,.013,.4),(.018,.504,.764),'#996644')
box(x,(0,.26,.4),(1.16,.01,.764),'#996644')
leaf=hinge(x,'part1L',(-.595,-.265,.4),'Z',(-94,0),2.8)
box(leaf,(.295,.009,0),(.59,.018,.79),'#DDDFAA')
box(leaf,(.53,-.013,0),(.02,.026,.14),'#555555')
for i,z in enumerate((.21,.59)):
    tray=slide(x,'part2T'+str(i+1),(.3,-.265,z),'Y',(-.365,0),1.8)
    box(tray,(0,.009,0),(.588,.018,.374),'#DDDFAA')
    box(tray,(0,.253,-.17),(.544,.468,.012),'#996644')
    for x0 in (-.266,.266):box(tray,(x0,.253,-.04),(.012,.468,.25),'#996644')
    box(tray,(0,.48,-.04),(.54,.012,.25),'#996644')
    box(tray,(0,-.013,0),(.14,.026,.02),'#555555')
""",plan['room'],tmp_path/'c')
    enforce(plan,s,data);enforce(plan,c,doors)
    return plan,dict(arch=data,fixture=doors)
def test_boxes(tmp_path):
    plan,data=fixture(tmp_path)
    a=arrange(plan,data)
    r=inspect(a,None,181)
    assert r['passed'] and sum(r['scans'].values())==543
    cfg=protocol(a)
    assert sum(s['frames'] for s in cfg['scope']['shots'])==900
    a['bodies'][1]['p'][2]-=.002
    assert not inspect(a,None,0)['passed']
    assert summary(a)['dynamic']==4
def test_joint_collision(tmp_path):
    import copy
    plan,d=fixture(tmp_path)
    sc=build(plan,d)
    barrier=dict(c=[1.56,1.36,.38],s=[.42,.12,.71],R=np.eye(3).tolist())
    sc['bodies'][0]['shapes'].append(barrier)
    r=inspect(sc,None,181)
    assert not r['initial'] and len(r['travel'])>0
    assert r['travel'][0]['joint'].endswith('1L')
def test_no_threshold_evasion(tmp_path):
    plan,data=fixture(tmp_path)
    m=plan['modules'][1]
    m['min_strokes']=4
    with pytest.raises(ValueError,match='Contract'):enforce(plan,m,data[m['id']])
    with pytest.raises(ValueError,match='unique'):apply('a=1\na=1\n',dict(edits=[dict(find='a=1',replace='a=2')]))
def test_sandbox(tmp_path):
    j=Job(tmp_path);plan=spec();m=plan['modules'][1]
    for i,code in enumerate(["import os","open('/tmp/file')","math.__dict__","__builtins__","x=body('bad',mass=3)"]):
        with pytest.raises(ValueError):execute(j,m,code,plan['room'],tmp_path/str(i))
    log=verify_chain(j.log);assert log['length']==10
    j.log.write_text(j.log.read_text().replace('tool.start','tool.tampered'))
    with pytest.raises(ValueError,match='event chain'):verify_chain(j.log)
def test_camera():
    plan=spec();c=plan['camera'];wh=[1536,1152]
    R=basis(c);assert np.allclose(R.T@R,np.eye(3))
    px,z=project(c,[2.,2.,1.],wh);assert np.allclose(px,[768,576])
    lines=[]
    for i,tag in enumerate('XYZ'):
        for start in ([.8,3.,.1],[1.6,2.6,.8],[1.5,1.9,.6]):
            ab=np.array([start,start+np.eye(3)[i]*.9])
            xy,_=project(c,ab,wh)
            lines.append(dict(axis=tag,start=xy[0]/wh*1000,end=xy[1]/wh*1000))
    fitted=fit(lines,{**c,'yaw_deg':c['yaw_deg']+2.5},wh)
    assert abs(fitted['fitted']['yaw_deg']-c['yaw_deg'])<.7
def test_geometry():
    for v,f,u,n in [rounded((1,.7,.1),.005,'x'),cylinder(.04,.06,.002,24),*cushion((.38,.4,.15),'pillow'),torus(.2,.01)]:
        assert np.isfinite(v).all() and len(v)==len(u)==len(n) and f.max()<len(v)
        face=np.cross(v[f[:,1]]-v[f[:,0]],v[f[:,2]]-v[f[:,0]])
        assert np.einsum('ij,ij->i',face,n[f].mean(1)).min()>-1e-8
def test_image(tmp_path):
    from PIL import Image
    sample=tmp_path/'invented.png';Image.new('RGB',(768,568)).save(sample)
    job=Job(tmp_path/'trial')
    p,info=ingest(job,sample)
    assert info['size']==[768,568] and info['sha256']==sha(sample)
    guide(p,spec()['camera'],[4,4,3],tmp_path/'grid.png')
    assert (tmp_path/'grid.png').exists()

def test_roundtrip_small_angles(tmp_path):
    from pxr import Usd,UsdGeom as G
    from forma.usd import orient
    from scipy.spatial.transform import Rotation
    path=str(tmp_path/'rotation.usd')
    stage=Usd.Stage.CreateNew(path)
    angles=[0,.01,.1,.3,.5,1.,-1.,1.6,2.5,-2.5,3.,5.,27.,91.,177.9,180.]
    transforms=[]
    for i,a in enumerate(angles):
        obj=G.Xform.Define(stage,'/Test%02d'%i)
        R=Rotation.from_euler('z',a,degrees=True).as_matrix()
        orient(obj,[1.,2.,0.],R);transforms.append(R)
    stage.GetRootLayer().Save()
    del stage,obj
    stage=Usd.Stage.Open(path)
    for i,R in enumerate(transforms):
        M=np.asarray(G.Xform.Get(stage,'/Test%02d'%i).GetLocalTransformation()).T
        assert np.max(abs(M[:3,:3]-R))<1.e-9

def test_recovery_never_reuses_review_or_altered_response(tmp_path,monkeypatch):
    from forma import receipts
    from forma.brain import MODEL
    from forma.common import atomic
    monkeypatch.setattr(receipts,'BASE',tmp_path)
    old=Job(tmp_path/'runs/first');new=Job(tmp_path/'runs/second')
    for job in [old,new]:
        dump(job.root/'workflow.json',dict(job=job.root.name,input_sha256='same',policy=dict(recover_exact_generation=True)))
    for num,tag in enumerate(['author_item','visual_final','isaac_review','visual_critique','survey'],1):
        folder=old.root/f'{num}';folder=old.root/'api'/('%04d_%s'%(num,tag))
        record=dict(id=num,model=MODEL,response_id='test-'+tag,label=tag,status='completed',input_tokens=8,
                        output_tokens=4,cached_tokens=0,reasoning_tokens=0)
        old.event('api.start',id=num,model=MODEL,stage=tag,request_sha256=tag)
        dump(folder/'usage.json',record);dump(folder/'request.json',dict(request_sha256=tag))
        atomic(folder/'result.txt','unit')
        old.event('api.end',**record,result_sha256=sha(folder/'result.txt'))
    old.event('job.end',status='FAILED')
    assert not receipts.recovery(new,MODEL)
    dump(old.root/'result.json',dict(status='FAILED',events=verify_chain(old.log)))
    cache=receipts.recovery(new,MODEL)
    assert set(cache)=={'author_item','survey'}
    value,row=receipts.lookup(cache['survey'],'survey',7,MODEL)
    assert row['input_tokens']==0 and row['recovered_from'].startswith('first/')
    atomic(old.root/'api/0005_survey/result.txt','tampered')
    assert not receipts.recovery(new,MODEL)
