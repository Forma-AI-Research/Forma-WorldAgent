from collections import Counter
import numpy as np
from PIL import Image
from forma.drafting import dispatch_edits,matched_repair
from forma.clearance import framing_points,branch_clouds,cloud

def test_surface_exposure_keeps_global_image_stable():
    from forma.lighting import surface_exposure
    scene=np.full((28,64),.63)
    adjust=surface_exposure(scene+.04,scene,lambda ev:scene+.23*ev)
    assert .12<adjust['ev']<.21 and adjust['mae_after']<1.
    assert surface_exposure(scene,scene,lambda ev:scene+.23*ev)['ev']==0.
    def clipped(ev):
        frame=scene+.23*ev
        if ev>0:frame[:2]=.99
        return frame
    assert surface_exposure(scene+.04,scene,clipped)['ev']==0.
    assert surface_exposure(scene+.26,scene,clipped)['ev']==0.

def test_route_evidence_once():
    def issue(remedy,severity='major'):return dict(remedy=remedy,severity=severity)
    requests=dict(a=[issue('placement')],b=[issue('shape'),issue('finish')],
            c=[issue('placement','critical')],d=[issue('opened')],shell=[issue('lighting')],e=[issue('finish')])
    tasks,direct,pending=dispatch_edits(requests,{'a','c'},{'b'},Counter(),True,['floor'])
    assert list(tasks)==['c','shell','d']
    assert direct=={'a':['placement'],'b':['finish']} and pending==['b','e']
    tasks,direct,pending=dispatch_edits(dict(b=requests['b'],e=requests['e']),set(),{'b'},Counter(),False,[])
    assert not pending and tasks=={'b':[issue('shape')],'e':[issue('finish')]}
    assert len(requests['b'])==2

def test_matched_image_pair(tmp_path):
    photo=tmp_path/'source.png'
    pic=Image.new('RGB',(920,600))
    pic.save(photo);pic.save(tmp_path/'reference.png')
    target=[110,200,520,700]
    frames=matched_repair(photo,tmp_path,'test',target,[100,165,530,690])
    assert len(frames)==2
    with Image.open(frames[0][1]) as a,Image.open(frames[1][1]) as b:
        assert a.size==b.size and a.size[0]<pic.size[0] and a.size[0]>.42*pic.size[0]

def test_sparse_appendage_has_a_collider_but_does_not_move_the_fit():
    I=np.eye(3).tolist()
    case=dict(c=[0,0,.4],s=[.64,.38,.80],R=I)
    tab=dict(c=[.51,-.08,.088],s=[.5,.04,.07],R=I,piece='tab')
    b=dict(id='a',R=I,p=[0,0,0],vis=[case,tab],shapes=[case,tab])
    m=dict(yaw_deg=0,size=case['s'])
    assert np.isclose(cloud(b)[:,0].max(),.76)
    parts=branch_clouds(b)
    assert len(parts)==2 and np.isclose(parts[1][:,0].max(),.76)
    assert np.isclose(framing_points(b,m)[:,0].max(),.32)
    # If the visible branch is itself a substantial part of the main form, keep it.
    assert np.isclose(framing_points(b,dict(m,size=[1.08,.38,.8]))[:,0].max(),.76)
