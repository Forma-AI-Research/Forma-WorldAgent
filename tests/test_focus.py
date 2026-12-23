"""Synthetic-only visibility and matched-border integration tests."""
import pytest
from forma.focus import body_buffer,zooms
from forma.common import Job,BASE,read,dump
from pathlib import Path
from PIL import Image
import numpy as np,os,shutil
def test_depth_buffer(tmp_path):
    v=np.array([[0,-.2,-.2],[0,.2,-.2],[0,0,.2]],np.float32)[:,[1,0,2]]
    f=np.array([[0,1,2]],np.int32)
    sc=dict(camera=dict(p=[0,0,0],hfov=60,yaw_deg=0,down_deg=0,roll_deg=0),
            bodies=[dict(id='front',R=np.eye(3).tolist(),p=[0,1,0]),dict(id='rear',R=np.eye(3).tolist(),p=[0,2,0])])
    dump(tmp_path/'meshes.json',[dict(key=k,body=k) for k in ('front','rear')])
    np.savez(tmp_path/'meshes.npz',frontv=v,frontf=f,rearv=v*4,rearf=f)
    ids,z,index=body_buffer(tmp_path,sc,(640,480))
    assert ids[240,320]==index['front'] and z[240,320]==pytest.approx(1.)
    assert ids[240,235]==index['rear'] and z[240,235]==pytest.approx(2.)
    assert ids[0,0]==0 and np.isinf(z[0,0])
def test_borders(tmp_path):
    src=BASE/'.runtime/bench03/case'
    if not (src/'scene.blend').is_file():
        # A clean checkout should exercise the same test without bundled scenes.
        import runpy
        bench=runpy.run_path(str(Path(__file__).with_name('bench.py')))['bench']
        bench(tmp_path/'fixture','final')
        src=tmp_path/'fixture/case'
    class Fixture:
        job=Job(tmp_path)
        photo=src/'reference.png'
        def module(self,k):return dict(id=k,box=[180,210,810,880],yaw_deg=0)
    for name in ['scene.json','scene.blend','meshes.npz','meshes.json']:shutil.copyfile(src/name,tmp_path/name)
    report=zooms(Fixture(),tmp_path,read(src/'scene.json'),['test'])
    assert len(report['test']['visible'])>5
    with Image.open(tmp_path/'focus/test_source.png') as a, Image.open(tmp_path/'focus/test_candidate.png') as b:
        assert abs(a.width/a.height-b.width/b.height)<.01
        p=np.asarray(a.convert('RGB').resize((240,180)),float)
        q=np.asarray(b.convert('RGB').resize((240,180)),float)
        assert np.abs(p-q).mean()<7.
