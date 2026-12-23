"""Regressions for custom triangles, downward returns and visibility."""
import ast,copy
from pathlib import Path
import numpy as np
import pytest
from scipy.spatial.transform import Rotation
from forma.assembly import bearing_height,build
from forma.contact_fit import fit,closed_skin
from forma.dynamics import configure
from forma.geometry import triangulate

I=np.eye(3).tolist()
P={'f':dict(name='f',kind='linen',scale=.5)}

def slab(c=(0.,0.,0.),s=(.76,1.1,.02),r=I):
    return dict(c=list(c),s=list(s),R=r)

def loops(section):
    verts=[];tri=[]
    for i,(x,y,z) in enumerate(section):
        verts.extend([[-x,-y,z],[x,-y,z],[x,y,z],[-x,y,z]])
        if i:
            for j in range(4):
                a=4*(i-1)+j;b=4*(i-1)+(j+1)%4
                tri.extend([[a,b,b+4],[a,b+4,a+4]])
    k=len(verts)-4
    tri.extend([[0,2,1],[0,3,2],[k,k+1,k+2],[k,k+2,k+3]])
    return dict(t='mesh',mat='f',verts=verts,faces=tri,smooth=False,
                **slab(s=np.ptp(verts,axis=0)))

def item(vis,shapes):
    return dict(id='curved',root='curved',p=[.12,.14,.53],R=I,module='q',mass=1.,joint=None,
        shapes=shapes,vis=[vis],support='under')

def overhang(yaw=0.):
    # A continuous cover with sparse corners and a lower peripheral return.
    q=loops([(.39,.56,-.01),(.39,.56,-.069),(.40,.57,-.069),(.40,.57,.01)])
    b=item(q,[slab()])
    b['R']=Rotation.from_euler('z',yaw,degrees=True).as_matrix().tolist()
    return b

def test_open_manifold_is_not_a_pad():
    q=loops([(.32,.2,-.05),(.32,.2,.05)])
    f=np.asarray(q['faces'])
    assert closed_skin(f)
    assert not closed_skin(f[:-2])
    flipped=f.copy();flipped[1]=flipped[1,::-1]
    assert not closed_skin(flipped)
    # Zero net flux alone would not detect two disconnected, closed skins.
    assert not closed_skin(np.vstack((f,f+8)))

@pytest.mark.parametrize('yaw',[0.,23.,-75.,140.])
def test_support_projection_does_not_seat_on_the_air(yaw):
    b=overhang(yaw)
    assert fit(b,P)
    meta=b['padded_contact']
    assert meta['overhang'] and meta['layers']==5 and meta['test_center']==[0.,0.,0.]
    base=slab(s=(.77,1.11,.12))
    parent=dict(id='under',root='under',mass=0.,p=[.12,.14,.46],R=b['R'],shapes=[base],
        support=None,vis=[dict(t='box',mat='f',**base)],joint=None)
    assert bearing_height([b],parent,base)==pytest.approx(.52)
    plan=dict(room=[3.,4.,2.8],camera={},palette=list(P.values()),modules=[{'id':'q'}])
    placed=build(plan,dict(q=dict(bodies=[b,parent],materials=[],lights=[])))
    assert placed['bodies'][0]['p'][2]==pytest.approx(.53042)
    assert bearing_height([b],parent,slab(s=(.89,1.4,.12)))==pytest.approx(.461)
    # Inside the return stays hollow. No volume below the support plane.
    for s in b['shapes']:
        d=np.abs((np.array([0.,0.,-.03])-s['c'])@s['R'])-.5*np.asarray(s['s'])
        assert np.max(d)>0

def test_compound_orientation_and_load_points():
    q=loops([(.25,.073,-.2),(.25,.073,.2)])
    boxes=[slab((0.,0.,z),(.47,.121,.09)) for z in [-.135,-.045,.045,.135]]
    b=item(q,boxes);original=copy.deepcopy(b)
    assert fit(b,P)
    note=b['padded_contact']
    assert note['orientation']=='back' and note['original']==4
    assert np.allclose(note['test_center'],np.mean([q['c'] for q in boxes],axis=0))
    assert note['test_height']==.09 and b['vis']==original['vis']
    for _,v,*_ in triangulate(b,P,lambda _:None):
        assert np.max(np.min([np.max(abs((v-s['c'])@s['R'])-.5*np.asarray(s['s']),1) for s in b['shapes']],0))<1.e-7
    assert configure(dict(bodies=[b],palette=list(P.values())))['stress']==[dict(id='curved',action='tip')]

def test_unfitted_observed_textile_still_gets_exercised():
    b=overhang();b['vis'][0]['faces'].pop()
    before=copy.deepcopy(b)
    assert not fit(b,P) and b==before
    cfg=configure(dict(bodies=[b],palette=list(P.values())))
    assert [x['action']for x in cfg['stress']]==['lift','release']
    assert b==before
    b['vis'][0]['mat']='wood'
    assert not configure(dict(bodies=[b],palette=list(P.values())))['stress']

def test_no_filling_a_container_or_missing_middle():
    for profile in [[(.40,.57,-.01),(.40,.57,.1),(.39,.56,.1),(.39,.56,.01)],
                    [(.18,.3,-.01),(.18,.3,-.07),(.4,.57,-.07),(.4,.57,.01)]]:
        b=item(loops(profile),[slab()])
        before=copy.deepcopy(b)
        assert not fit(b,P) and b==before

def test_short_face_rim():
    path=Path(__file__).resolve().parents[1]/'workers/isaac.py'
    fn=next(f for f in ast.parse(path.read_text()).body if getattr(f,'name','')=='face_probes')
    env=dict(np=np)
    exec(compile(ast.Module([fn],type_ignores=[]),str(path),'exec'),env)
    basic,extra=[list(env['face_probes']([slab()],np.zeros(3),np.eye(3),rim=t))for t in [False,True]]
    assert len(basic)==18 and len(extra)==72
    def exposed(q):return q[1][0]>.99 and -.01<q[0][2]<-.007
    assert not any(map(exposed,basic)) and any(map(exposed,extra))
    for pt,n in extra:
        assert np.max(np.abs(pt)/[.38,.55,.01])==pytest.approx(1.)
        assert np.dot(pt,n)>0
