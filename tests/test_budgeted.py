"""Local-only tests. They do not call a model or access past run directories."""
import json,uuid,hashlib,threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest,numpy as np
from forma.budget import charge,Ledger,Limit
from forma.brain import Brain,MODEL
from forma.common import Job,dump,read
from forma.publish import verify_chain
from forma import fitting
from forma.optics import project

def test_receipt_cases():
    assert charge(dict(input_tokens=200000,output_tokens=60000))['standard_usd']==4.4
    v=charge(dict(input_tokens=10000,output_tokens=2000,input_tokens_details=dict(cache_write_tokens=2500,cached_tokens=5000)))
    assert v['standard_usd']==pytest.approx(.127) and v['ceiling_usd']==.18 and not v['cache_write_estimated']
    with pytest.raises(ValueError):charge(dict(input_tokens=272001))
    with pytest.raises(ValueError):charge(dict(input_tokens=5000,input_tokens_details=dict(cache_write_tokens=2500,cached_tokens=5000)))
def test_ledger_concurrency(tmp_path):
    j=Job(tmp_path);bill=Ledger(j,4.4)
    def reserve(k):
        try:bill.reserve(k,'author',10000,2500);return True
        except Limit:return False
    with ThreadPoolExecutor(max_workers=5) as pool:holds=list(pool.map(reserve,range(25)))
    assert sum(holds)==15
    for i,ok in enumerate(holds):
        if ok:bill.lost(i)
    assert bill.stats()['reserved_usd']==0 and bill.stats()['unresolved_usd']==3
    with pytest.raises(Limit):bill.reserve('a','author',10000,2500)
def test_interleaved_model_receipts(tmp_path,monkeypatch):
    job=Job(tmp_path);job.dollar_limit=4.4
    b=Brain(job)
    def request(body):
        assert json.loads(body)['service_tier']=='default'
        return dict(model=MODEL,id=uuid.uuid4().hex,service_tier='default',status='completed',
            usage=dict(input_tokens=800,output_tokens=60,input_tokens_details=dict(cached_tokens=0,cache_write_tokens=640)),
            output=[dict(type='message',content=[dict(type='output_text',text='ok')])])
    monkeypatch.setattr(b,'request',request)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda k:b.ask('author_'+str(k),'room',tokens=700),range(14)))==['ok']*14
    assert b.stats()['fresh_calls']==14
    assert len({q['id'] for q in b.usage})==14
    assert read(job.root/'billing.json')['reserved_usd']==0
    assert read(job.root/'usage.json')['standard_usd']==pytest.approx(.14112)
    assert verify_chain(job.log)['length']==28

def test_disposable_device_selection(monkeypatch):
    from forma import compute
    monkeypatch.setenv('FORMA_RENDER_DEVICE','auto')
    monkeypatch.setenv('FORMA_MIN_FREE_MIB','65000')
    quiet=['0, GPU-U, 3200, 77000, 1','1, GPU-C, 10, 80500, 0','2, GPU-H, 14000, 64000, 0']
    hot=[quiet[0].replace('77000, 1','77000, 75'),*quiet[1:]]
    assert compute.available_devices([quiet,quiet,quiet],65000)==[(1,'GPU-C'),(0,'GPU-U')]
    assert compute.available_devices([quiet,hot,quiet],65000)==[(1,'GPU-C')]
    monkeypatch.setattr(compute.time,'sleep',lambda t:None)
    monkeypatch.setattr(compute.subprocess,'check_output',lambda *a,**kw:'\n'.join([hot[0],hot[2]]))
    monkeypatch.setattr(compute.os,'getloadavg',lambda:(12,12,12))
    monkeypatch.setattr(compute.os,'sched_getaffinity',lambda pid:set(range(256)))
    devices,threads,samples=compute.resources(True)
    assert len(samples)==7 and all(device=='CPU' for _,device in devices)
    assert threads*len(devices)<=96


def test_ambiguous_calibration():
    cam=dict(p=[2,.6,1.1],yaw_deg=.4,down_deg=4.,roll_deg=0,hfov=72.)
    cv=dict(camera=dict(cam,hfov=31.,yaw_deg=-1),support=80,axis_support=[12,24,42])
    assert not fitting.reliable(cv)
    assert fitting.align(cam,cv)['hfov']==72.
    assert fitting.align(cam,cv,81)['hfov']==81.
    other=dict(cam,yaw_deg=-32.)
    cv['camera']=dict(other,hfov=89.)
    assert fitting.reliable(cv) and fitting.align(other,cv)['hfov']==89.

def test_budget_waits_for_real_receipt(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    ledger=Ledger(Job(tmp_path),4.4)
    ledger.book('one','author_a',128000,32000)
    with ThreadPoolExecutor(max_workers=1) as pool:
        f=pool.submit(ledger.book,'two','author_b',128000,3000)
        assert not f.done()
        ledger.settle('one',dict(standard_usd=.16,ceiling_usd=.2))
        assert f.result(timeout=3)==1.4
    ledger.unsent('two')
    assert ledger.stats()['reserved_usd']==0

def test_corrections_are_line_addressed():
    from forma.drafting import rewrite
    code='x=1\ny=1\nz=x+y\n'
    assert rewrite(code,dict(edits=[dict(first=2,last=2,code='y=5\nq=7'),dict(first=3,last=3,code='z=x+y+q')]))=='x=1\ny=5\nq=7\nz=x+y+q\n'
    with pytest.raises(ValueError):rewrite(code,dict(edits=[dict(first=2,last=2,code=''),dict(first=2,last=3,code='z=0')]))
    with pytest.raises(ValueError):rewrite(code,dict(edits=[dict(first=0,last=1,code='')]))

def test_unbounded_group_vocabulary():
    from forma.director import normalize,INDEX
    ex=dict(id='new-tool',title='arbitrary custom item',nominal=[.63,1.77,.45],evidence='photo',
            box=[0,2,460,865],loose=['carrier','A','B'],installed=[],hinges=2,slides=1,strokes=2,motion='unknown')
    groups=normalize([ex,ex],{'shell'})
    assert groups[0]['min_free']==3 and groups[1]['min_hinges']==2
    assert len(set(x['id'] for x in groups))==2
    assert not any(k in json.dumps(INDEX) for k in ['family','controls','task_chair','storage'])
    with pytest.raises(ValueError):normalize([dict(ex,strokes=4)],set())
