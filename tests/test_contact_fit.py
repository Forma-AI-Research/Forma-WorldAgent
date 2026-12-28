import copy
import numpy as np
import pytest
from collections import Counter
from scipy.spatial.transform import Rotation
from forma.contact_fit import fit,layer_boxes,role
from forma.geometry import triangulate
from forma.dynamics import configure
from forma.drafting import dispatch_edits
from forma.structure import sample_box,clear_rect

PALETTE={'p':dict(name='p',kind='fabric',scale=.5)}
I=np.eye(3).tolist()

def article(tilt=0.,yaw=0.,kind='mesh'):
    r=Rotation.from_euler('y',tilt,degrees=True).as_matrix().tolist()
    angle=Rotation.from_euler('z',yaw,degrees=True).as_matrix().tolist()
    s=[.34,.5,.12];x,y,z=np.array(s)*.5
    vertices=[[-x,-y,-z],[x,-y,-z],[x,y,-z],[-x,y,-z],
              [-x,-y,z],[x,-y,z],[x,y,z],[-x,y,z]]
    faces=[[0,3,2],[0,2,1],[4,5,6],[6,7,4],[0,1,5],[0,5,4],[3,7,6],[3,6,2],
           [1,2,6],[1,6,5],[0,4,7],[0,7,3]]
    model=dict(t=kind,mat='p',R=r,c=[0.,0.,.3],s=s,style='puffed',seam='p')
    if kind=='mesh':model.update(verts=vertices,faces=faces,smooth=True)
    return dict(id='free',root='free',module='example',R=angle,p=[0.,0.,.2],mass=1.5,joint=None,
                vis=[model],shapes=[dict(c=[0.,0.,.3],s=[.3,.42,.1],R=r)],support=None)
def contains(b,v):
    miss=[(abs((v-q['c'])@q['R'])-.5*np.array(q['s'])).max(axis=1)for q in b['shapes']]
    return np.asarray(miss).min(axis=0).max()<1.e-8

@pytest.mark.parametrize('tilt,yaw,form',[(0,0,'mesh'),(11,52,'mesh'),(87,-17,'soft'),(0,-153,'soft')])
def test_slices_cover_all_vertices_and_edges(tilt,yaw,form):
    b=article(tilt,yaw,form);before=copy.deepcopy(b)
    assert fit(b,PALETTE)
    assert b['vis']==before['vis']
    note=b['padded_contact']
    assert note['test_center']==before['shapes'][0]['c']
    assert note['test_height']==before['shapes'][0]['s'][2]
    assert len(b['shapes'])==note['layers'] and note['max_exposed_mm']>2
    for _,v,f,*_ in triangulate(b,PALETTE,lambda _:None):
        assert contains(b,v)
        for x in (.1,.36,.72):
            assert contains(b,v[f[:,0]].astype(float)*x+v[f[:,2]].astype(float)*(1-x))
    cached=copy.deepcopy(b)
    assert not fit(b,PALETTE) and b==cached

@pytest.mark.parametrize('condition',['hole','fixed','attached','mixed','sparse','unpadded','named_piece','wheel'])
def test_no_solidification(condition):
    b=article()
    if condition=='hole':b['vis'][0]['faces']=b['vis'][0]['faces'][2:]
    if condition=='fixed':b['mass']=0.
    if condition=='attached':b['joint']=dict(parent='station')
    if condition=='mixed':b['vis'].append(dict(t='trim',mat='different'))
    if condition=='sparse':b['shapes'][0]['s']=[.1,.2,.1]
    if condition=='unpadded':b['vis'][0]['t']='box'
    if condition=='named_piece':b['shapes'][0]['piece']='stem'
    if condition=='wheel':b['shapes'][0]['type']='wheel'
    old=copy.deepcopy(b)
    assert not fit(b,PALETTE) and b==old

def test_layer_boundaries_cut_edges_between_vertices():
    v=np.array([[.1,.2,0.],[2.,.2,1.],[.46,.8,1.],[.46,-1.,0.]])
    assert len(layer_boxes(v,np.array([[0,1,2],[2,3,0]]),9))==9

def test_lifting_a_loose_article_first():
    loose=article()
    support=article()
    support['id']=support['root']='support'
    loose['support']='support'
    angled=article(90);angled['id']=angled['root']='vertical'
    for v in (loose,support,angled):assert fit(v,PALETTE)
    cfg=configure(dict(bodies=[support,loose,angled]))
    assert [(r['action'],r['id'])for r in cfg['stress']]==[
        ('lift','free'),('release','free'),('tip','vertical'),('lift','support'),('release','support')]

def test_single_parent_edits_rotate_untried_owners():
    req={k:[dict(severity='major',remedy='shape')] for k in ['shell','s','h','l']}
    args=dict(moved=set(),colors=set(),counts=Counter(),fields=['walls'],final=True,
              prominence=dict(s=.015,h=.028,l=.07))
    selected,_,_=dispatch_edits(req,**args)
    assert list(selected)==['shell','l','h']
    second,_,_=dispatch_edits(req,**args,attempted=set(selected))
    assert list(second)==['shell','s']
    req['l'][0]['severity']='critical'
    after,_,_=dispatch_edits(req,**args,attempted=set(selected))
    assert 'l' in after

def test_sample_ribs_do_not_hide_the_main_shelf():
    d=np.zeros((44,70))+.0002
    d[:32,:68]=.318
    d[:10,-1]=.321
    d[32:36,:45]=(np.arange(180).reshape(4,45)+3)*.001
    assert np.allclose(sample_box(d,.70,.44),[680.,320.,318.])

def test_sample_band_search_matches_exhaustive():
    rng=np.random.default_rng(164)
    assert sample_box(np.full((12,7),np.nan),.7,.9) is None
    for _ in range(28):
        grid=rng.integers(-10,117,size=(10,13)).astype(float)
        grid[0,:3]=np.nan
        expected=max((clear_rect(grid>=i)[0]*i for i in np.unique(grid) if i>0),default=0)
        size=sample_box(grid*.001,.013,.010)
        assert np.prod(size)==pytest.approx(expected)
