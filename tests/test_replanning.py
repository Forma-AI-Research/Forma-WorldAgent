"""Generic tests. No access to external images or model endpoints."""
from copy import deepcopy
from collections import Counter
from pathlib import Path
import shutil
from types import SimpleNamespace
import jsonschema
import numpy as np
from PIL import Image
import pytest
from forma import replanning as rp,feedback,coordination as co,source_details,clearance
from forma.common import Job,dump,read
from forma.drafting import dispatch_edits
from test_clearances import build_example

def unit():
    return dict(id='stand',origin=[1,2,0],yaw_deg=0,size=[1,.4,1],loose=['main','guess'],
                installed=[],actions=[dict(child='turn',parent='main')],structures=[],primary=['main'],
                details={'guess':[400,122,440,148]},title='old')

def proposal(**kw):
    return dict(dict(module='stand',target='main',category='new',structure='two rails',
                 evidence='two separate edges',size_m=[1.1,0,0],confidence='clear',add_piece=''),**kw)

def test_actual_replacement_does_not_reassign_physics():
    old=unit()
    new=rp.propose(old,proposal(add_piece='rail'))
    assert new['size']==[1.1,.4,1] and new['title']=='new'
    assert new['structures'][0]['name']=='rail' and 'two rails' in rp.brief(new)
    assert new['actions']==old['actions'] and new['loose']==old['loose'] and old==unit()
    refined=rp.propose(new,proposal(target='rail',structure='arched',size_m=[.10,0,0]))
    assert refined['structures'][0]['description']=='arched' and refined['size']==new['size']
    small=rp.propose(old,proposal(target='stand_guess',size_m=[.1,.15,0]))
    assert small['size']==old['size'] and small['title']==old['title']
    assert small['interpretations']['guess']['category']=='new'
    assert rp.propose(new,proposal(add_piece='rail')) is None

@pytest.mark.parametrize('kw',[dict(target='unknown'),dict(confidence='uncertain'),dict(module='other'),
         dict(size_m=[-1,0,0]),dict(size_m=[0,np.nan,0]),dict(evidence=''),dict(add_piece='../x')])
def test_ignore_unreliable_proposals(kw):
    assert rp.propose(unit(),proposal(**kw)) is None

def test_blind_photo_slots_independent_of_guesses(tmp_path):
    job=Job(tmp_path)
    photo=tmp_path/'in.png'
    Image.fromarray(np.random.default_rng(101).integers(0,256,(900,1400,3),dtype=np.uint8)).save(photo)
    m=unit();m['box']=[100,120,510,300]
    m['details']['disputedObject']=m['details'].pop('guess')
    m['loose'][1]='disputedObject'
    folder=tmp_path/'crops'
    source_details.prepare(photo,[m],folder,inventory=True)
    def ask(label,prompt,images,schema,**kw):
        assert label=='independent_details' and len(images)==1
        assert not any(x in (prompt+images[0][0]) for x in ('disputedObject','stand'))
        assert (folder/'slots.png').read_bytes()!=(folder/'overview.png').read_bytes()
        row=dict(slot=1,confidence='clear',category='fixture',cues=['parallel edges','two supports'],structure='cross bar')
        reply=dict(items=[row,dict(row,slot=8)])
        jsonschema.validate(reply,schema)
        return reply
    out=rp.blind_read(SimpleNamespace(job=job,ask=ask),photo,folder)
    assert len(out)==1
    rp.seed([m],[dict(out[0],clear=False)])
    assert 'interpretations' not in m
    rp.seed([m],out)
    assert 'fixture' in rp.brief(m)
    assert read(folder/'independent.json')['records']==out
    def fail(*a,**kw):raise OSError('offline')
    assert rp.blind_read(SimpleNamespace(job=job,ask=fail),photo,folder)==[]

def scene():
    eye=np.eye(3).tolist()
    def box(z,w):
        return dict(t='box',c=[0,0,z],R=eye,s=[w,.4,.2],mat='tone')
    body=dict(id='stand_main',module='stand',R=eye,p=[1.,2.,0.],vis=[box(.1,1.),box(.9,.5)])
    return dict(bodies=[body,dict(body,id='stand_guess',vis=[box(.25,.2)])],palette=[dict(name='tone',color='red')])

def finding(**kw):
    return dict(dict(module='stand',target='main',band='lower',metric='span_x',remedy='shape',
              severity='minor',evidence='narrow',fix='widen'),**kw)

def test_parameter_memory_survives_branch_rollback(tmp_path):
    journal=feedback.Journal(Job(tmp_path))
    m=unit();plan=dict(modules=[m]);sc=scene()
    first=tmp_path/'first';second=tmp_path/'second';third=tmp_path/'third'
    review=dict(findings=[finding()])
    key=feedback.issue(m,finding())
    journal.observe(first,sc,plan,review)
    journal.assigned(first,{'stand'})
    sc['bodies'][0]['vis'][1]['s'][0]=.79
    journal.observe(second,sc,plan,dict(findings=[finding(evidence='lower edge too short')]))
    rec=read(second/'feedback.json')['effects'][key]
    assert not rec['changed'] and rec['reported_again']
    high=journal.prioritize(first,plan,review['findings'])[0]
    assert high['severity']=='major' and high['prior_effect'] and high['debt']==1
    assert review['findings'][0]['severity']=='minor'
    journal.assigned(first,{'stand'})
    sc=scene();sc['bodies'][0]['vis'][0]['s'][0]=1.078
    journal.observe(third,sc,plan,dict(findings=[]))
    rec=read(third/'feedback.json')
    assert rec['parent']=='first' and rec['effects'][key]['changed']
    assert not rec['effects'][key]['reported_again'] and rec['effects'][key]['after']['value']==1.078

def test_position_improving_does_not_escalate(tmp_path):
    journal=feedback.Journal(Job(tmp_path))
    plan=dict(modules=[unit()]);sc=scene()
    review=dict(findings=[finding(metric='position',remedy='placement')])
    for i,err in enumerate((20,7)):
        folder=tmp_path/str(i)
        dump(folder/'projection_check.json',{'stand':{'primary':dict(actual=[err,0,err+80,80],goal=[0,0,80,80])}})
        journal.observe(folder,sc,plan,review)
        journal.assigned(folder,{'stand'})
    assert journal.prioritize(folder,plan,review['findings'])[0]['severity']=='minor'

def test_recolor_cannot_fix_shape():
    m=unit();sc=scene()
    def sample(metric):
        return feedback.measure(sc,m,finding(target='guess',metric=metric,band='whole'),feedback.extract(sc,m),{})
    shape=sample('identity');finish=sample('finish')
    sc['palette'][0]['color']='blue'
    assert not feedback.change(shape,sample('identity'))
    assert feedback.change(finish,sample('finish'))

def test_trace_specific_obstruction_and_sweep_separately():
    def box(x,y,z,name,stroke=''):
        return np.array([x,y,z]),np.array([.2,.1,.15]),np.eye(2),stroke,name
    m=dict(modules=[dict(id=k,ground=True) for k in ('a','b','c')],room=[3,3,3])
    sets={'a':[box(1.,1.,.2,'a_body')],
          'b':[box(1.45,1.,.2,'b_corner'),box(1.44,1.,.2,'b_leaf','b_leaf')],
          'c':[box(1.42,1.,1.2,'c_upper')]}
    assert not co.trace(sets,m,{'a':[-.12,0.]})
    link,=co.trace(sets,m,{'a':[.08,0.]})
    assert link['neighbor']=='b' and link['constraints'][0]['stroke']=='b_leaf'
    assert link['constraints'][1]['shortfall_m']==pytest.approx(.039)
    assert link['neighbor_wall_travel_m']==pytest.approx(1.328)
    link['projection_error']=[10.,3.]
    req={'a':[finding(module='a')]}
    assert co.select([link],req,[],Counter()) is None
    assert co.select([link],req,['a'],Counter())==link
    link['mesh_at_goal']=[['a_body','b_corner']]
    assert co.select([link],req,[],Counter())==link
    assert co.select([link],req,[],Counter({'joint:a|b':1})) is None

def test_atomic_selection_protects_urgent_findings():
    req={k:[finding(module=k,severity='major',joint=k in ('a','b'))] for k in ('shell','a','b','c','d')}
    req['c'][0].update(severity='critical')
    selected,_,waiting=dispatch_edits(req,set(),set(),Counter(),False,['walls'],joint=('a','b'))
    assert set(selected)=={'shell','a','b','c'} and waiting==['d']

def test_replan_and_pair_reach_the_actual_compiler(tmp_path,monkeypatch):
    job=Job(tmp_path);job.freeze_actions=True;job.priorities={}
    st=build_example(job)
    parent=tmp_path/'start'
    sc=st.scene(parent)
    shutil.copyfile(st.photo,parent/'reference.png')
    before=deepcopy(st.module('bench'))
    orig=deepcopy(st.module('unseen'))
    fixed=deepcopy(before['actions'])
    calls={}
    p=proposal(module='bench',target='main',size_m=[round(before['size'][0]*1.05,4),0.,0.],category='unit')
    link=dict(owner='bench',neighbor='unseen',projection_error=[15,2],mesh_at_goal=[['bench_main','unseen_main']],
              constraints=[dict(shortfall_m=.08)],proxy_at_goal=[],delta_m=[.08,0.])
    def ask(label,prompt,images,schema,**kw):
        k=label.removeprefix('edit_')
        calls[k]=(prompt,images)
        assert 'Coordinated refit' in prompt
        old=st.codes[k].splitlines()
        if k=='bench':
            assert 'two rails' in prompt
            code=old[1].replace('d-.06','d-.065')
            i=2
        else:
            code=old[2].replace('(.03,0,h','(.02,0,h')
            i=3
        return dict(reason='refit',edits=[dict(first=i,last=i,code=code)])
    monkeypatch.setattr(st.brain,'ask',ask)
    review=dict(passed=False,change_camera=False,change_exposure=False,palette_edits=[],moves=[],
                findings=[finding(module='bench',severity='major')],blocked=[link],replans=[p])
    st.feedback.observe(parent,sc,st.plan,review)
    st.tune(review,parent,sc,False)
    assert set(calls)=={'bench','unseen'}
    assert [z[1] for z in calls['bench'][1][:2]]==[z[1] for z in calls['unseen'][1][:2]]
    child=tmp_path/'child'
    sc2=st.scene(child)
    assert st.module('bench')['actions']==fixed and st.module('bench')['size'][0]==p['size_m'][0]
    assert st.module('unseen')['size']==orig['size']
    assert st.plan['joint_fit']==dict(owner='bench',neighbor='unseen')
    assert st.versions['bench']>1 and st.versions['unseen']>1
    assert read(parent/'plan.json')['modules'][1]==before
    assert read(child/'coverage.json')['passed'] and read(child/'coverage.json')['actions']['bench']==1
    st.feedback.observe(child,sc2,st.plan,review)
    effect=next(iter(read(child/'feedback.json')['effects'].values()))
    assert effect['changed'] and effect['reported_again']

def test_review_only_binds_evidence_with_a_real_target():
    review=dict(findings=[],replans=[proposal(target='absent'),proposal(confidence='uncertain')])
    plan=dict(modules=[unit()])
    rp.bind_findings(plan,review)
    assert not review['findings']
    review['replans']=[proposal(category='',size_m=[0,.48,0])]
    rp.bind_findings(plan,review)
    rp.bind_findings(plan,review)
    assert len(review['findings'])==1 and review['findings'][0]['metric']=='span_y'

def test_unnecessary_joint_program_edit_can_be_declined(tmp_path,monkeypatch):
    job=Job(tmp_path);job.freeze_actions=True;job.priorities={}
    st=build_example(job)
    version=st.versions['unseen']
    def ask(label,prompt,images,schema,**kw):
        result=dict(reason='only translation needed',edits=[])
        jsonschema.validate(result,schema)
        return result
    monkeypatch.setattr(st.brain,'ask',ask)
    st.patch('unseen','repack',[('photo',st.photo,640)],full=True,allow_repack=True)
    assert st.versions['unseen']==version

def test_promote_stalled_minor_in_existing_slots():
    rows={k:[finding(module=k,severity='major')] for k in ['shell','m1','m2','m3']}
    rows['m3'][0].update(debt=3,original_severity='minor')
    chosen,_,waiting=dispatch_edits(rows,set(),set(),Counter(),True,['floor'])
    assert 'm3' in chosen and 'shell' in chosen and len(chosen)==2
