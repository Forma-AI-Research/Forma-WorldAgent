import copy
from types import SimpleNamespace
from threading import Event
from PIL import Image
import pytest
from forma import adaptive,focus,structure,alignment
from forma.common import read,sha
from forma.local_details import attention,review_views,owner_detail,clip_box

def observations():
    return {
        'a':{'thin':dict(target=[20,5,160,9],visible=[21,6,149,7],pixels=50),
             'side':dict(target=[6,6,27,27],visible=None,pixels=0)},
        'b':{'primary':dict(target=[925,903,985,979],visible=[2,103,28,150],pixels=390)},
        'c':{'primary':dict(target=[50,50,980,890],visible=[53,53,945,900],pixels=80000)}
    }

def test_visible_length_keeps_thin_observed_object():
    raw=observations();prev=copy.deepcopy(raw);choices=attention(raw)
    assert {r['part']for r in choices}=={'side','primary'}
    assert {r['owner']for r in choices}=={'a','b'}
    for aspect in [.61,1.,2.45]:
        for r in choices:
            left,top,right,bottom=clip_box(r,aspect)
            assert 0<=left<right<=1000 and 0<=top<bottom<=1000
            x,y,u,v=r['target']
            assert left<=x and right>=u and top<=y and bottom>=v
    assert raw==prev

def test_focus_is_diagnostic_and_relinked_to_the_same_evidence(tmp_path):
    for n,wh,shade in [('pic.jpg',(680,450),'red'),('reference.png',(760,507),'gray')]:
        Image.new('RGB',wh,shade).save(tmp_path/n)
    src=tmp_path/'pic.jpg';a=sha(src);dst=tmp_path/'reference.png';b=sha(dst)
    pics=[]
    observed=review_views(tmp_path,src,observations(),pics)
    assert len(pics)==1 and len(observed)==2
    rec=read(tmp_path/'detail_pairs.json')
    assert rec['rows']==observed and rec['sha256']==sha(pics[0][1])
    with Image.open(pics[0][1])as img:
        assert img.getpixel((88,146))[0]>245 and img.getpixel((511,145))[0]==128
    assert owner_detail(tmp_path,'a',pics)['part']=='side'
    assert not owner_detail(tmp_path,'c',pics)
    assert sha(src)==a and sha(dst)==b
    pics[0][1].write_bytes(b'incomplete')
    with pytest.raises(ValueError,match='changed'):owner_detail(tmp_path,'a',[])

def test_ordinary_subjects_do_not_add_images(tmp_path):
    assert not review_views(tmp_path,None,{'c':observations()['c']},[])
    assert not list(tmp_path.iterdir())

def test_crop_overlaps_mesh_but_does_not_drive_assessment(monkeypatch,tmp_path):
    entered=Event();checked=Event()
    w=SimpleNamespace(plan={'actions_frozen':True,'modules':[]})
    def crop(work,root,scene,keys):
        assert root==tmp_path and keys==['other']
        entered.set()
        assert checked.wait(5)
    def mesh(sc,root,n):
        assert entered.wait(5)
        assert n==181 and root==tmp_path
        return {'passed':False}
    def verify(sc,root,mods,illustrate):
        checked.set();return {'passed':illustrate}
    monkeypatch.setattr(adaptive,'inspect',mesh)
    monkeypatch.setattr(alignment,'select_views',lambda plan,prior:['other'])
    monkeypatch.setattr(focus,'zooms',crop)
    monkeypatch.setattr(structure,'inspect',verify)
    assert adaptive.review_inputs(w,tmp_path,{},None)==({'passed':False},{'passed':True})
