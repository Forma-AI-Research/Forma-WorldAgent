"""Generic room and construction probes. These tests never use a production scene."""
import ast
from pathlib import Path
import numpy as np
import pytest
from forma.common import Job
from forma import enclosure,structure,field_review
from forma.assembly import execute,build
from forma.drafting import local_mesh,validate_inventory
from forma.surfaces import field
from forma.interaction import resolve

ROOM=[4.,5.,3.]
WALLS="""a=fixed('arch')
box(a,(W/2,D/2,-.05),(W,D,.10),'#444444')
box(a,(W/2,D/2,H+.06),(W,D,.12),'#EEEEEE')
for x in [-.06,W+.06]:box(a,(x,D/2,H/2),(.12,D,H),'#AAAABB')
box(a,(W/2,D+.06,H/2),(W,.12,H),'#AAAABB')
"""
def shell(tmp_path):
    return execute(Job(tmp_path),dict(id='shell',mode='shell',origin=[0.,0.,0.],yaw_deg=0.,open_program=True,size=ROOM),
                   WALLS,ROOM,tmp_path/'module')
def test_boundary_completion_and_secondary_view(tmp_path):
    data=shell(tmp_path);ctx={'classification':'indoor'}
    assert not enclosure.inspect(data['bodies'],ROOM,ctx)['passed']
    change=enclosure.complete(data,ROOM,ctx)
    assert change['after']['passed']
    assert len(change['applied'])==2
    assert change['applied'][0]['side']=='front' and change['applied'][0]['material']=='shell_rgb_AAAABB'
    assert not enclosure.complete(data,ROOM,ctx)['applied']
    data['bodies'][0]['shapes'].pop()
    check=enclosure.inspect(data['bodies'],ROOM,ctx)
    assert not check['passed'] and not check['faces']['front']['vis']['gaps']
    assert len(enclosure.complete(data,ROOM,ctx)['applied'])==1

@pytest.mark.parametrize('kind',['open','uncertain'])
def test_do_not_enclose_without_evidence(tmp_path,kind):
    data=shell(tmp_path)
    assert not enclosure.complete(data,ROOM,dict(classification=kind))['applied']
    assert len(data['bodies'][0]['shapes'])==5

def test_do_not_fill_architectural_passage(tmp_path):
    data=shell(tmp_path)
    ctx=dict(classification='indoor',apertures=[dict(side='front',uv=[.5,0,.8,.7],evidence='exposed doorway')])
    result=enclosure.complete(data,ROOM,ctx)
    assert result['after']['passed']
    for kind in ('vis','shapes'):
        gaps=enclosure.inspect(data['bodies'],ROOM,dict(classification='indoor'))['faces']['front'][kind]['gaps']
        assert gaps==[[2.,0.,3.2,2.1]]

def test_orthographic_depth_uses_front_and_not_rear():
    geom=[(structure.CORNERS*[1.,1.,.3],structure.TRIS,'#AAAAAA')]
    z,_=structure.raster(geom,np.array([-.5,-.5,-.15]),np.array([.5,.5,.15]),30,30)
    assert np.allclose(z,.15,atol=1.e-6)
    assert np.isfinite(z).all()

@pytest.mark.parametrize('infill,visible,physical',[
    ("",.45,.45),
    ("proxy(a,(0,0,.35),(.90,.4,.6))",.45,.05),
    ("box(a,(0,0,.35),(.90,.4,.6),'#CCBBAA')",.05,.05)])
def test_opened_access_is_evidence_not_a_capacity_threshold(tmp_path,infill,visible,physical):
    m=dict(id='fixture',origin=[2.,2.,0.],yaw_deg=63.,size=[1.,.5,.7],mode='movable',open_program=True,
           actions=[dict(parent='case',child='leaf',role='door')])
    code="""a=body('case',mass=30)
box(a,(0,.22,.35),(1.,.04,.70),'#BBBBBB')
for x in (-.48,.48):box(a,(x,0,.35),(.04,.42,.7),'#CCCCCC')
""" +infill+"""
l=hinge(a,'leaf',(-.49,-.27,0),limits=(-95,0))
box(l,(.49,.01,.35),(.98,.02,.70),'#606060')
"""
    data=execute(Job(tmp_path),m,code,ROOM,tmp_path/'module')
    sc=build(dict(room=ROOM,camera={},modules=[m],palette=[]),{'fixture':data})
    local_mesh(sc,tmp_path,0)
    report=structure.inspect(sc,tmp_path,[m],True)
    row=report['openings'][0]
    assert report['passed']  # Service covers may have no storage at all.
    assert row['mesh']['from_panel']['p10_p50_p90_mm'][1]==pytest.approx(visible*1000,abs=1.)
    assert row['collision']['from_panel']['p10_p50_p90_mm'][1]==pytest.approx(physical*1000,abs=1.)
    assert (tmp_path/'inspection.png').is_file()
    path=row['sample_corridor_whd_mm']
    # A visually clear opening can be blocked only in the physical proxy.
    assert path[0]>800 and path[2]==pytest.approx(min(physical,visible)*1000,abs=1.)
    from forma.gallery import build as gallery
    (tmp_path/'scene.usd').write_bytes(b'fixture')
    from forma.common import dump
    dump(tmp_path/'scene.json',sc)
    gallery(tmp_path,dict(structure=report,visual={'opened':[dict(module='fixture',parent='case',judgment='<script>test()</script>')]}),tmp_path)
    page=(tmp_path/'openings.html').read_text()
    assert page.count('data:image/png;base64')==3
    assert '<script>test()' not in page and 'fixture_leaf' in page

@pytest.mark.parametrize('overhang',[False,True])
def test_tray_open_area_distinguishes_overhead_obstruction(tmp_path,overhang):
    m=dict(id='fixture',origin=[2.,2.,0.],yaw_deg=17.,size=[1.,.6,.8],mode='movable',open_program=True,
           actions=[dict(parent='case',child='tray',role='drawer')])
    code="""a=body('case',mass=30)
box(a,(0,.25,.4),(1.,.04,.8),'#CCCCCC')
box(a,(0.,0.,.02),(1.,.5,.04),'#FFFFFF')
""" + ("box(a,(0.,0.,.7),(1.,.8,.03),'#CCCCCC')\n" if overhang else "")+"""
t=slide(a,'tray',(0.,0.,.2),limits=(-.4,0))
box(t,(0.,0.,.01),(.8,.44,.02),'#888888')
for x in (-.39,.39):box(t,(x,0,.08),(.02,.44,.16),'#888888')
for y in (-.21,.21):box(t,(0,y,.08),(.8,.02,.16),'#888888')
"""
    data=execute(Job(tmp_path),m,code,ROOM,tmp_path/'module')
    sc=build(dict(room=ROOM,camera={},modules=[m],palette=[]),{'fixture':data})
    local_mesh(sc,tmp_path,0)
    report=structure.inspect(sc,tmp_path,[m])
    assert report['passed']
    sample=report['openings'][0]
    assert 'sample_corridor_whd_mm' not in sample
    assert sample['tray_whd_mm']==pytest.approx([760,140,400],abs=8)
    w,h,d=sample['top_access_whd_mm']
    assert w==pytest.approx(760,abs=8) and h==pytest.approx(140,abs=2)
    assert d==pytest.approx(200 if overhang else 400,abs=6)
    assert sample['mesh']['from_top_center']['p10_p50_p90_mm'][1]==pytest.approx(140,abs=1)

def test_sparse_ribs_are_not_mistaken_for_subcompartments():
    depth=np.full((90,120),.161)
    depth[:,11::22]=.158
    assert structure.sample_box(depth,.6,.45)==[600.,450.,158.]
    depth[:,:60]=np.nan
    assert structure.sample_box(depth,.6,.45)==[300.,450.,158.]
    assert structure.sample_box(depth*0.,.6,.45) is None

def test_branch_frames_keep_identity_and_contacts(tmp_path):
    m=dict(id='fixture',mode='movable',origin=[1.,1.,0.],yaw_deg=94.,size=[1.,.5,.7],open_program=True,
           installed=[],loose=['case'],structures=[dict(parent='case',name=name,basis='observed',description='support') for name in ['near','far']])
    code="""a=body('case',mass=20)
box(a,(0,0,.1),(.8,.4,.2),'#AAAAAA')
for name,side in [('near',1),('far',-1)]:
 p=frame(part(a,name),(side*.24,0,.2))
 box(p,(0,0,.21),(.04,.04,.42),'#555555')
 tube(p,[(0,0,0),(0,.2,.3)],.004,'#555555')
"""
    data=execute(Job(tmp_path),m,code,ROOM,tmp_path/'module')
    validate_inventory(m,data)
    rows=structure.branch_check(data['bodies'],m)
    assert len(rows)==2 and all(r['passed'] and r['elements']==2 for r in rows)
    data['bodies'][0]['shapes'][-1].pop('piece')
    with pytest.raises(ValueError,match='far'):validate_inventory(m,data)

def test_opening_plan_is_separate_from_motion():
    plan=dict(modules=[dict(id='shell'),dict(id='casework',loose=['unit'],installed=[],min_hinges=1,min_slides=0)],approximations=[])
    data=dict(actions=[dict(module='casework',role='door',parent='unit',child='cover',requires=[])],
              additions=[],structures=[],interiors=[],assumptions=[])
    with pytest.raises(ValueError,match='appearance'):resolve(plan,{},data)
    data['interiors']=[dict(module='casework',parent='unit',children=['cover'],accepts='no',purpose='access',space='occupied')]
    assert resolve(plan,{},data)['modules'][1]['interiors'][0]['accepts']=='no'

def test_large_fields_get_their_own_review():
    fields={k:dict(score=95,evidence='test',fix='test',visible=True) for k in field_review.FIELDS}
    fields['overhead'].update(score=0,visible=False)
    fields['walls']['score']=74
    v=dict(fields=fields,findings=[],passed=True)
    field_review.assess(v)
    assert not v['passed'] and v['below_target']==['walls'] and v['findings'][0]['module']=='shell'

def test_dynamic_probe_reaches_sides_of_a_thin_layer():
    src=Path(__file__).resolve().parents[1]/'workers/isaac.py'
    fn=next(n for n in ast.parse(src.read_text()).body if getattr(n,'name','')=='face_probes')
    env={'np':np}
    exec(compile(ast.Module([fn],type_ignores=[]),str(src),'exec'),env)
    pts=list(env['face_probes']([dict(c=[0,0,0],s=[2.,1.,.05],R=np.eye(3))],np.zeros(3),np.eye(3)))
    assert len(pts)==18 and sum(abs(n[2])<.001 and abs(p[2])<.021 for p,n in pts)==12

@pytest.mark.parametrize('kind',['resilient','seamed','marble','tile'])
def test_metric_finishes(kind):
    images=field(dict(name='panel',kind=kind,roughness=.42,scale=1.,metallic=0.,color='#EBDDCC'),128)
    assert images['color'].shape==(128,128,3)
    assert all(np.isfinite(a).all() for a in images.values())
