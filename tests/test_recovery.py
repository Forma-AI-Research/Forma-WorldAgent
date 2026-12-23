"""Synthetic provenance checks. No external requests and no job dependencies."""
import pytest,json
from forma import receipts
from forma.common import Job,dump,sha,atomic,read
from forma.publish import verify_chain
from forma.brain import stream_error,RemoteError,Brain,MODEL

def synthetic(tmp_path,monkeypatch):
    monkeypatch.setattr(receipts,'BASE',tmp_path)
    parent=Job(tmp_path/'runs'/'prior')
    nxt=Job(tmp_path/'runs'/'next')
    plan=dict(modules=[dict(id='sample')])
    for job in (parent,nxt):
        dump(job.root/'analysis/contract.json',plan)
        dump(job.root/'workflow.json',dict(job=job.root.name,files={'src/forma/kit.py':'kit_hash'},input_sha256='photo_hash',
             policy={'recover_programs_after_outage':True}))
    parent.event('job.start',workflow=sha(parent.root/'workflow.json'))
    parent.event('input.ingested',sha256='photo_hash')
    parent.event('contract.frozen',sha256=sha(parent.root/'analysis/contract.json'))
    f=parent.root/'programs/sample/v001/input/build.py'
    atomic(f,'size = 0.7\n')
    parent.event('module.accepted',module='sample',version=1,sha256=sha(f))
    parent.event('assembly.built',revision='r001')
    atomic(parent.root/'revisions/r001/source/sample.py',f.read_bytes())
    parent.event('gate.pass',gate='mesh_and_sweep',revision='r001')
    parent.event('job.end',status='FAILED',type='OSError')
    dump(parent.root/'result.json',dict(status='FAILED',type='OSError',events=verify_chain(parent.log)))
    return parent,nxt,plan,f

def test_model_outage_recovery(tmp_path,monkeypatch):
    parent,nxt,plan,f=synthetic(tmp_path,monkeypatch)
    codes=receipts.latest_programs(nxt,plan)
    assert codes=={'sample':f.read_text()}
    proof=read(nxt.root/'program_recovery.json')
    assert proof['parent']=='prior' and proof['programs']['sample']['sha256']==sha(f)
    assert read(nxt.root/'progress.json')['provenance']==sha(nxt.root/'program_recovery.json')
    assert not (nxt.root/'revisions').exists()

@pytest.mark.parametrize('fault',['photo','kit','selected','candidate','ledger','contract','disabled','hold','incomplete','status'])
def test_reject_old_or_untrusted_source(tmp_path,monkeypatch,fault):
    parent,nxt,plan,f=synthetic(tmp_path,monkeypatch)
    wf=read(nxt.root/'workflow.json')
    if fault=='photo':wf['input_sha256']='other'
    if fault=='kit':wf['files']['src/forma/kit.py']='changed'
    if fault=='disabled':wf['policy']['recover_programs_after_outage']=False
    dump(nxt.root/'workflow.json',wf)
    if fault=='selected':atomic(f,'other')
    if fault=='candidate':atomic(parent.root/'revisions/r001/source/sample.py','other')
    if fault=='ledger':atomic(parent.log,parent.log.read_bytes().replace(b'input.ingested',b'bad'))
    if fault=='contract':dump(nxt.root/'analysis/contract.json',{})
    if fault=='incomplete':plan['modules'].append(dict(id='extra'))
    if fault in ['hold','status']:
        result=read(parent.root/'result.json')
        if fault=='hold':result['status']='HOLD'
        else:result['type']='ValueError'
        dump(parent.root/'result.json',result)
    assert receipts.latest_programs(nxt,plan) is None
    assert not (nxt.root/'program_recovery.json').exists()

def test_stream_handling():
    secret='test_only_token_938'
    with pytest.raises(OSError) as error:stream_error(dict(type='error',message='bad '+secret),secret)
    assert secret not in str(error.value)
    with pytest.raises(RemoteError):stream_error(dict(type='error',error=dict(code='invalid_api_key')),secret)

def test_lost_message_retries_same_request(tmp_path,monkeypatch):
    job=Job(tmp_path/'fixture')
    brain=Brain(job)
    payloads=[]
    def respond(raw):
        payloads.append(raw)
        if len(payloads)==1:return dict(status='failed')
        return dict(id='test',model=MODEL,status='completed',usage={},
           output=[dict(type='message',content=[dict(type='output_text',text='ok')])])
    monkeypatch.setattr(brain,'request',respond)
    monkeypatch.setattr('forma.brain.time.sleep',lambda seconds:None)
    assert brain.ask('probe','test',attempts=2)=='ok'
    assert len(payloads)==2 and payloads[0]==payloads[1]
    assert [json.loads(s)['event'] for s in job.log.read_text().splitlines()]==['api.start','api.retry','api.end']
    assert brain.stats()['fresh_calls']==1

def test_budget_source_replay_separate_opt_in(tmp_path,monkeypatch):
    parent,nxt,plan,f=synthetic(tmp_path,monkeypatch)
    lines=[json.loads(x) for x in parent.log.read_text().splitlines()][:-1]
    atomic(parent.log,''.join(json.dumps(x)+'\n' for x in lines))
    parent=Job(parent.root)
    outcome=dict(status='HOLD',type='Hold',error='visual acceptance not reached')
    parent.event('job.end',**outcome)
    dump(parent.root/'result.json',dict(**outcome,events=verify_chain(parent.log)))
    assert receipts.latest_programs(nxt,plan) is None
    wf=read(nxt.root/'workflow.json')
    wf['policy']['recover_source_after_budget']=True
    dump(nxt.root/'workflow.json',wf)
    assert receipts.latest_programs(nxt,plan)=={'sample':f.read_text()}
    assert read(nxt.root/'program_recovery.json')['outcome']=='HOLD'

def test_appearance_only_with_applied_record(tmp_path):
    dump(tmp_path/'workflow.json',dict(model=MODEL))
    p=tmp_path/'api/0001_visual_final/result.txt'
    dump(p,dict(change_camera=False,palette_edits=[],scores={'details':0},passed=True))
    api=dict(event='api.end',status='completed',label='visual_final',model=MODEL,response_id='test',id=1,result_sha256=sha(p))
    op=dict(event='vision.rework',seq=2,exposure=-.2)
    assert receipts.author_edits(tmp_path,[api],{})==({},[])
    assert receipts.author_edits(tmp_path,[api,op],{})[0]==dict(exposure=-.2)
    dump(p,dict(change_camera=True,palette_edits=[]))
    with pytest.raises(ValueError):receipts.author_edits(tmp_path,[api,op],{})

def test_checkpoint_uses_furthest_execution_then_most_recent():
    def round_trip(name,depth):
        rows=[dict(event='assembly.built',revision=name),dict(event='gate.pass',gate='mesh_and_sweep',revision=name)]
        if depth>=1:rows.append(dict(event='isaac.verified',mode='pilot'))
        if depth>=2:rows.append(dict(event='isaac.verified',mode='full'))
        if depth>=3:rows.append(dict(event='migration.verified'))
        return rows
    rows=round_trip('a',1)+round_trip('b',2)+round_trip('c',2)+round_trip('d',0)
    def select():return receipts.checkpoint([dict(row,seq=i+1) for i,row in enumerate(rows)])
    assert select()['revision']=='c'
    rows.extend(round_trip('e',3)+round_trip('f',1))
    assert select()['revision']=='e'
    assert receipts.checkpoint([dict(event='assembly.built',revision='new')]) is None
