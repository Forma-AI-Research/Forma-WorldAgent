"""Regression tests for reuse, request length, stage order and obstruction feedback."""
from copy import deepcopy
from types import SimpleNamespace as NS
import pytest
from forma import brain,adaptive,incremental_review as ir
from forma.common import read,dump,sha
from forma.vision import ACTION_REVIEW

def test_text_shortens_without_dropping_criticism():
    schema=deepcopy(ACTION_REVIEW)
    for label in ('visual_final','visual_critique'):
        forms=[brain.review_form(label,schema,i) for i in range(3)]
        assert len({brain.concise(label,'test',i) for i in range(3)})==3
        for f in forms:
            assert set(f['required'])==set(schema['required'])
            for k in ('scores','fields','missing','opened','findings','replans'):
                assert f['properties'][k]==schema['properties'][k]
        assert [f['properties']['moves']['maxItems'] for f in forms]==[12,4,2]
        assert list(forms[0]['properties'])[:3]==['scores','summary','missing']
    assert schema==ACTION_REVIEW
    assert brain.concise('author_any','same',2)=='same'
    assert brain.concise('layout','p',0)!=brain.concise('layout','p',1)

def item(tmp,name):
    return NS(root=tmp/name,scene=dict(camera=[1],bodies=[dict(id='bin',mass=1)],palette=['a']),contacts={})

def test_only_contact_diff_allowed(tmp_path):
    a=item(tmp_path,'r001');b=item(tmp_path,'r002')
    b.scene['bodies'][0]['contact_profile']=1
    assert ir.contact_delta(a.scene,b.scene)==['bin']
    for k,val in (('camera',[2]),('palette',['b']),('lights',[])):
        assert not ir.contact_delta(a.scene,dict(b.scene,**{k:val}))
    b.scene['bodies'][0]['mass']=2
    assert not ir.contact_delta(a.scene,b.scene)
    assert not ir.contact_delta(a.scene,a.scene)

def test_reuse_is_traceable_and_immutable(tmp_path):
    a=item(tmp_path,'r001');b=item(tmp_path,'r002')
    b.scene['bodies'][0]['contact_profile']=1;b.contacts={'bin':1}
    job=NS(root=tmp_path,accelerated=True,event=lambda *a,**kw:None)
    work=NS(plan=dict(actions_frozen=True),job=job,photo=tmp_path/'photo')
    dump(work.photo,'evidence')
    for c in (a,b):
        dump(c.root/'scene.json',c.scene);dump(c.root/'plan.json',work.plan)
    for n in ('scene.blend','meshes.json','meshes.npz','textures.json','top.png','reference.png','compute_final.json'):
        dump(a.root/n,n)
    dump(a.root/'render.json',dict(mode='final',mesh_index=sha(a.root/'meshes.json')))
    dump(a.root/'blend_check.json',dict(sha256=sha(a.root/'scene.blend')))
    v=dict(passed=False,candidate_sha256=sha(a.root/'reference.png'),reference_sha256=sha(work.photo))
    dump(a.root/'visual.json',v);a.reports={'final':v}
    dump(a.root/'appearance_lock.json',{n:sha(a.root/n) for n in ('visual.json','scene.json','plan.json')})
    assert not ir.reuse(work,a,b,'final')
    assert ir.reuse(work,a,b,'full')=='r001'
    assert read(b.root/'visual.json')==v and not (b.root/'scene.usd').exists()
    proof=read(b.root/'appearance_reuse.json')
    ir.verify_reuse(b.root,proof)
    dump(b.root/'reference.png','altered')
    with pytest.raises(ValueError):ir.verify_reuse(b.root,proof)

def test_motion_signature_across_stages(tmp_path):
    a=item(tmp_path,'r001');b=item(tmp_path,'r002')
    obs=dict(kind='OBB',a='bin',b='wall',joint='bin',unit='m',first=.1,last=.3,depth_m=.004,sample_count=2)
    scan=dict(initial=[],travel=[obs])
    dump(a.root/'solids.json',scan)
    log=[]
    m=ir.Repairs(NS(event=lambda name,**kw:log.append((name,kw))))
    m.observe(a,'geometry',[obs])
    with pytest.raises(ValueError):m.check(a,b,'geometry',scan)
    change=[dict(kind='FORCE_TRAVEL',id='bin')]
    m.observe(a,'pilot',change)
    assert change[0]['earlier_obstruction']['previous_attempts']==1
    m.check(a,b,'pilot',dict(travel=[dict(obs,depth_m=.003)]))
    assert not log[-1][1]['skipped']
    m.observe(a,'full',[dict(obs,kind='MESH')])
    m.check(a,b,'full',dict(travel=[dict(obs,first=.2)]))
    assert not log[-1][1]['skipped']
    m.observe(a,'full',[dict(obs,kind='MESH')])
    b.contacts['bin']=1
    m.check(a,b,'full',scan)
    assert m.pending is None

def test_rejected_geometry_takes_no_focus_view(tmp_path,monkeypatch):
    from forma import focus,alignment,structure
    monkeypatch.setattr(focus,'zooms',lambda *a:pytest.fail('unrequested view'))
    monkeypatch.setattr(alignment,'select_views',lambda *a:['bin'])
    monkeypatch.setattr(adaptive,'inspect',lambda *a:False)
    monkeypatch.setattr(structure,'inspect',lambda *a,**k:True)
    assert adaptive.review_inputs(NS(plan=dict(actions_frozen=True,modules=[])),tmp_path,{},None,defer=True)==(False,True)

def test_paired_evidence_missing_is_not_a_pass(tmp_path,monkeypatch):
    calls=[]
    def missing(job,r,sc,mode):
        calls.append(mode)
        return r/'full',dict(passed=True)
    monkeypatch.setattr(adaptive,'test',missing)
    pipe=object.__new__(adaptive.Pipeline)
    pipe.job=NS(event=lambda *a,**kw:None)
    c=adaptive.Candidate(tmp_path,{}, {}, {})
    pipe.evaluate(c,'pilot')
    assert 'full' not in c.reports
    pipe.evaluate(c,'full')
    assert calls==['full'] and all(not c.reports[k]['passed'] for k in ('pilot','full'))
