import runpy
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import pytest
from forma.common import Job,read,dump,Hold
from forma import interaction,alignment
from forma.vision import assess_action_review,SCORES
from forma.adaptive import Pipeline,merit,STAGES
from forma.assembly import execute
from forma.contacts import Boxes
from test_clearances import build_example

def test_options():
    policy=runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/start.py'))['compact_policy']
    p=policy()
    assert p['freeze_actions'] is True and 'interaction' not in p and 'focus' not in p and 'minimum' not in p
    assert policy(skip_action_freeze=True)['freeze_actions'] is False
    with pytest.raises(ValueError):policy(skip_action_freeze=True,brief='hello')

def test_independent_program_and_registration(tmp_path):
    job=Job(tmp_path);job.freeze_actions=True
    job.priorities=dict(brief='')
    st=build_example(job)
    assert 'mode' not in read(tmp_path/'analysis/interaction_contract.json')
    assert st.plan['actions_frozen'] is True
    stage=tmp_path/'r001'
    sc=st.scene(stage)
    assert read(stage/'coverage.json')['actions']['bench']==1
    rows=alignment.measure(st.plan,sc)
    assert len(rows)==3 and 'center_delta' in rows[0]
    assert rows==read(stage/'coverage.json')['projections']
    assert rows==alignment.measure(read(stage/'plan.json'),read(stage/'scene.json'))
    assert st.module('bench')['actions'][0]['child']=='rail'
    stale=deepcopy(sc['bodies'])
    next(b for b in stale if b['joint'])['joint']['test']='response'
    with pytest.raises(ValueError):interaction.validate(st.module('bench'),stale)
    changed=dict(st.module('bench'),loose=['main','controller'])
    with pytest.raises(ValueError):interaction.validate(changed,sc['bodies'])
    assert st.scene(tmp_path/'r002')==sc

def test_prerequisite_geometry(tmp_path):
    job=Job(tmp_path)
    plan=dict(modules=[dict(id='shell'),dict(id='unit',mode='movable',origin=[0,0,0],size=[1,1,2],yaw_deg=0,loose=['case'],
        installed=[],min_hinges=1,min_slides=1,open_program=True)],approximations=[])
    actions=[dict(module='unit',parent='case',child='leaf',role='door',requires=[]),
             dict(module='unit',parent='case',child='tray',role='bin',requires=['leaf'])]
    response=dict(additions=[],actions=actions,targets=[],assumptions=['estimated'])
    m=interaction.resolve(plan,dict(focus=[]),response)['modules'][1]
    code="""a=body('case',mass=70,support='floor')
box(a,(0,0,.05),(1,1,.10),'#cccccc')
b=hinge(a,'leaf',(-.48,-.55,.9),limits=(-95,0))
box(b,(.48,0,0),(.96,.04,1.4),'#eeeeee')
t=slide(a,'tray',(0,-.25,.55),limits=(-.35,0))
box(t,(0,0,0),(.78,.4,.16),'#ababab')
action(t,requires=[b])
"""
    data=execute(job,m,code,[4.,5.,3.],tmp_path/'v1')
    bodies=data['bodies']
    assert interaction.validate(m,bodies)==2
    boxes=Boxes(data)
    samples=[pose for k,pos,pose,mask in boxes.scans(3) if k=='unit_tray']
    assert len(samples)==3 and samples[0][boxes.ix['unit_leaf'],1]<-.54
    assert abs(samples[0][boxes.ix['unit_leaf'],3])<.12
    bodies[-1]['joint']['requires']=[]
    with pytest.raises(ValueError):interaction.validate(m,bodies)
    actions[-1]['requires']=[]

def test_visible_omission_outweighs_mean():
    rev=dict(passed=True,scores={s:96 for s in SCORES},mean=96.,findings=[],
             missing=[dict(module='a',evidence='gap',fix='model missing object')])
    assess_action_review(rev)
    assert not rev['complete'] and not rev['passed']
    acceptable=dict(rev,complete=True,missing=[],mean=84.,findings=[])
    geometry=dict(passed=True,issues=[])
    assert merit(dict(geometry=geometry,draft=acceptable),'draft')>merit(dict(geometry=geometry,draft=rev),'draft')

@pytest.mark.parametrize('case',['clean','visual','physics','geometry','missing_trace','bad_edit','repair','offline','offline_rtx'])
def test_selection_and_publication(tmp_path,monkeypatch,case):
    """The shorter simulation fixtures still exercise the real round controller,
    packaging, unpacked zip hashes and review report path."""
    from forma import adaptive
    from forma.common import sha
    from PIL import Image
    import json,zipfile
    job=Job(tmp_path)
    policy=read(Path(__file__).resolve().parents[1]/'policy.json')
    job.limits=policy['review_limits']
    work=SimpleNamespace(job=job,plan={'approximations':[],'patch':0},codes={},modules={},
                         brain=SimpleNamespace(stats=lambda:dict(calls=0)))
    work.photo=tmp_path/'test.png'
    Image.new('RGB',(720,540)).save(work.photo)
    dump(tmp_path/'input/manifest.json',dict(name='test.png'))
    order=[];visual_ids=[]
    ctl=SimpleNamespace(work=work,job=job,quality=[],extra_contact={},review=None)
    def edit(*args):
        work.plan['patch']+=1
        if case=='bad_edit':raise ValueError('invalid correction')
    ctl.repair=edit;work.tune=edit
    def scene(r):
        sc=dict(bodies=[],palette=[],patch=work.plan['patch'])
        for key in ('scene.json','plan.json','meshes.json','protocol.json','textures.json','meshes.npz'):
            dump(r/key,sc)
        for name in ('textures','source'):(r/name).mkdir()
        return sc
    ctl.scene=scene
    def review(w,r,sc,final,prior):
        visual_ids.append((r.name,sc['patch'],final))
        if case=='offline':
            from forma.brain import NotSubmitted
            raise NotSubmitted('metadata unavailable')
        v=dict(passed=case not in ('visual','bad_edit'),scores={s:90 for s in SCORES},
               mean=90.-sc['patch'],complete=True,findings=[],summary='fixture',candidate_sha256=sha(r/'reference.png'))
        dump(r/'visual.json',v)
        return v
    def render(job,r,sc,mode):
        for name in ('reference.png','top.png','scene.blend'):dump(r/name,sc)
        dump(r/'blend_check.json',dict(passed=True,sha256=sha(r/'scene.blend')))
    def inspect(sc,*args):
        if case=='geometry':return dict(passed=False,initial=[dict(kind='OBB',a='a',b='b',depth_m=.01)],travel=[])
        return dict(passed=True,initial=[],travel=[])
    def usd(job,r):
        dump(r/'scene.usd',read(r/'scene.json'))
        return dict(passed=True,usd_sha256=sha(r/'scene.usd'))
    def test(job,r,sc,mode):
        order.append(mode)
        bad=mode=='full' and (case in ('physics','missing_trace') or case=='repair' and sc['patch']==0)
        folder=r/mode
        dump(folder/'rtx.json',[])
        if case!='missing_trace':dump(folder/'demo.npz',[])
        dump(folder/'pilot_verified.json',dict(passed=True,mode='pilot',version=sha(r/'scene.usd'),checks={},issues=[]))
        return folder,dict(passed=not bad,version=sha(r/'scene.usd'),checks={} if case=='missing_trace' else
                           dict(demo=dict(passed=True,trace_sha256=sha(folder/'demo.npz'))),
                           issues=[dict(kind='REST',id='a')] if bad else [])
    def migrate(job,r,sc):
        order.append('migration');adaptive.seal(job,r)
        return r/'migration',dict(passed=True,version=sha(r/'scene.usd'))
    def rtx(*args):
        if case=='offline_rtx':
            from forma.brain import RemoteError
            raise RemoteError('no response')
        return dict(passed=True)
    for k,func in dict(render=render,inspect=inspect,compare=review,ordinary=lambda sc,report:report['initial'],
                       usd=usd,test=test,deliverable=migrate,review_rtx=rtx,
                       release=lambda work,r,*a:dict(status='PASS',revision=r.name)).items():
        monkeypatch.setattr(adaptive,k,func)
    info=adaptive.run_stages(ctl)
    ledger=read(tmp_path/'review_rounds.json')
    assert [r['stage'] for r in ledger]==list(STAGES)
    assert 'pilot' not in order and 'full' in order and 'migration' in order
    assert 'film' not in order and 'film' not in STAGES
    assert info['revision']==ledger[-1]['selected']
    assert all(len(row['attempts'])<=row['limit'] for row in ledger)
    assert (info['status']=='PASS')==(case in ('clean','repair'))
    if case in ('offline','offline_rtx'):
        key='final' if case=='offline' else 'rtx'
        assert info['unresolved']==[key] and info['qualification'][key]['unavailable']
        assert 'film' not in info and info['usd']['passed']
    if case=='visual':
        assert [len(row['attempts']) for row in ledger[1:3]]==[job.limits[k] for k in ('draft','final')]
        assert ledger[1]['selected']=='r001' and ledger[2]['selected']=='r%03d'%(job.limits['draft']+1)
        assert visual_ids[job.limits['draft']][1]==0
    if case=='repair':assert order.count('full')==2 and len(ledger[5]['attempts'])==2
    if info['status']=='REVIEW':
        dest=tmp_path/'delivery'
        assert read(dest/'report.json')['unresolved']==info['unresolved']
        assert not (dest/'motion.mp4').exists()
        with zipfile.ZipFile(dest/'scene_runtime.zip') as z:
            assert z.read('scene.json')==(tmp_path/'revisions'/info['revision']/'scene.json').read_bytes()
        verify=runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/verify_run.py'))['check_rounds']
        events=[json.loads(l) for l in job.log.read_text().splitlines()]
        result=dict(status='REVIEW',revision=info['revision'],sha256=info['usd']['usd_sha256'])
        assert verify(tmp_path,events,dict(policy=policy),result,info)['unresolved']==sorted(info['unresolved'])
        with pytest.raises(ValueError):verify(tmp_path,events,dict(policy=policy),dict(result,status='PASS'),info)
