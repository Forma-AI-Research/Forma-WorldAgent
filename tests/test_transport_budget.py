"""Exercise preflight, reserves and corrective review with no external calls."""
import json,ssl
from types import SimpleNamespace
import pytest
from forma.brain import Brain,MODEL,NotSubmitted
from forma.budget import Ledger,Limit,estimate
from forma.common import Job,read,dump

def test_reconnect_only_before_post(monkeypatch,tmp_path):
    secret='x'*44
    monkeypatch.delenv('FORMA_API_KEY_FILE',raising=False)
    monkeypatch.setenv('FORMA_API_KEY',secret)
    monkeypatch.setattr('forma.brain.time.sleep',lambda t:None)
    log=[]
    class Fake:
        def __init__(self,*args,**kwargs):
            self.sock=SimpleNamespace(settimeout=lambda t:None)
        def connect(self):
            log.append('connect')
            if len(log)==1:raise ssl.SSLEOFError('disconnected during TLS')
        def request(self,verb,path,*args,**kwargs):
            assert self.auto_open==0
            log.append(verb)
        def getresponse(self):
            return SimpleNamespace(status=200,will_close=False,
                    read=lambda:json.dumps(dict(id=MODEL)).encode(),getheader=lambda *a:'application/json')
        def close(self):log.append('close')
    monkeypatch.setattr('forma.brain.http.client.HTTPSConnection',Fake)
    r=Brain.request(b'{}')
    assert r['_transport']['preflight_tries']==2
    assert log==['connect','close','connect','GET','POST','close']

def test_preflight_no_unresolved_charge(monkeypatch,tmp_path):
    job=Job(tmp_path);job.dollar_limit=2.04
    ai=Brain(job)
    def offline(payload):raise NotSubmitted('metadata verification failed')
    monkeypatch.setattr(ai,'request',offline)
    with pytest.raises(NotSubmitted):ai.ask('layout','test')
    s=read(tmp_path/'billing.json')
    assert not s['ambiguous'] and not s['active'] and not s['ceiling_usd']

def test_lost_post_keeps_reservation(monkeypatch,tmp_path):
    job=Job(tmp_path);job.dollar_limit=2.04
    ai=Brain(job)
    monkeypatch.setattr('forma.brain.time.sleep',lambda x:None)
    def close(payload):raise OSError('connection lost after POST')
    monkeypatch.setattr(ai,'request',close)
    with pytest.raises(OSError):ai.ask('author_fixture','probe')
    s=read(tmp_path/'billing.json')
    assert len(s['ambiguous'])==2 and s['ceiling_usd']==s['unresolved_usd']>0

def test_bounded_image_reservations():
    assert estimate('',None,'',['view'],[(700,620)])<estimate('',None,'',['view'],[(2000,1600)])
    with pytest.raises(ValueError):estimate('',None,'',['view'],[])

def test_smaller_run_budget(tmp_path):
    job=Job(tmp_path);ledger=Ledger(job,2.04)
    def put(id,label,incoming,out,used):
        ledger.reserve(id,label,incoming,out)
        ledger.settle(id,dict(standard_usd=used,ceiling_usd=used))
    put('1','layout',80000,4000,.62)
    for j in range(3):put(str(j+2),'visual_critique',31500,3100,.174)
    with pytest.raises(Limit):ledger.reserve('5','visual_critique',31500,3100)
    put('6','visual_final',39400,4000,.241)
    put('7','isaac_review',25200,2100,.12)
    assert ledger.stats()['standard_usd']==pytest.approx(1.503)

def test_review_includes_generic_geometry_feedback():
    from forma.vision import REVIEW,PROGRAM_REVIEW
    fields=PROGRAM_REVIEW['properties']
    assert set(fields)==set(REVIEW['properties'])|{'moves'}
    assert set(PROGRAM_REVIEW['required'])==set(fields)
    assert set(fields['moves']['items']['properties'])=={'id','dx','dy','yaw_deg'}

def test_reduced_budget_respects_output_floor_and_cash_limit(tmp_path):
    j=Job(tmp_path);bill=Ledger(j,1.45)
    bill.reserve(1,'layout',83000,2000)
    bill.settle(1,dict(standard_usd=.882,ceiling_usd=.904))
    n=bill.fit_review('visual_final',31000,3456)
    assert 2400<=n<3456
    bill.reserve(2,'visual_final',31000,n)
    with pytest.raises(Limit):bill.reserve(3,'visual_critique',6400,1920)
    bill.settle(2,dict(standard_usd=.212,ceiling_usd=.217))
    assert bill.fit_review('isaac_review',18000,1792)==1792
    assert bill.fit_review('isaac_review',30100,1792)==1024
    with pytest.raises(Limit):bill.reserve(4,'isaac_review',30100,1024)

def test_size_reduction_preserves_views_and_proof(tmp_path):
    import base64,io
    from PIL import Image
    from forma.brain import visual_request
    from forma.common import sha,sha_bytes
    job=Job(tmp_path);bill=Ledger(job,1.42)
    bill.reserve('1','layout',84000,4000)
    bill.settle('1',dict(standard_usd=.931,ceiling_usd=.962))
    p=job.root/'figure.png'
    Image.new('RGB',(1600,1200),(31,34,45)).save(p)
    before=sha(p)
    inputs=[('angle'+str(i),p,1600) for i in range(4)]
    images,data,bound=visual_request(job,bill,'visual_critique',inputs,'a'*4400,None,'')
    assert len(data)==9 and len(images)==4
    for i,meta in enumerate(images):
        raw=base64.b64decode(data[2*i+2]['image_url'].split(',')[1])
        assert meta['sent_sha256']==sha_bytes(raw) and meta['sha256']==before
        assert meta['size']==Image.open(io.BytesIO(raw)).size
        assert 512<=meta['size'][0]<1600
    assert sha(p)==before
    assert bill.fits_review('visual_critique',bound)
    bill.reserve('2','visual_critique',bound,bill.fit_review('visual_critique',bound,2816))
    with pytest.raises(Limit):bill.reserve('3','visual_critique',bound,1920)

def test_focus_prioritizes_real_obstructions():
    from forma.vision import inspect_targets
    mods=[dict(id='m1',min_hinges=8,min_slides=7,min_strokes=6,box=[200,220,380,634]),
          dict(id='m2',min_hinges=5,min_slides=6,min_strokes=11,box=[100,210,810,934])]
    assert inspect_targets(mods,None,True)==['m1']
    assert inspect_targets(mods,None,False)==[]
    prior=dict(findings=[dict(module='m2',severity='major')])
    assert inspect_targets(mods,prior,True)==['m2']

def test_budget_after_expensive_cold_start(tmp_path):
    job=Job(tmp_path);job.accelerated=True
    ledger=Ledger(job,4.4)
    ledger.reserve('initial','survey',120000,27000)
    ledger.settle('initial',dict(standard_usd=2.04,ceiling_usd=2.05))
    ledger.reserve('more','edit_complex',45000,20000)
    ledger.settle('more',dict(standard_usd=1.20,ceiling_usd=1.21))
    for label,bound,tokens,used in [('visual_critique',35000,3100,.17),
                                      ('edit_mechanism',17400,2450,.07),
                                      ('visual_final',39800,4000,.23),
                                      ('isaac_review',28900,2100,.11)]:
        if not label.startswith('edit'):assert ledger.fits_review(label,bound)
        offered=ledger.fit_review(label,bound,tokens)
        assert offered==tokens
        ledger.book(label,label,bound,offered)
        assert ledger.stats()['reserved_usd']+ledger.stats()['ceiling_usd']<=4.4
        ledger.settle(label,dict(standard_usd=used,ceiling_usd=used))
    with pytest.raises(Limit):ledger.reserve('oops','visual_critique',30300,3100)
    assert ledger.stats()['ceiling_usd']==pytest.approx(3.84)

def test_receipt_only_compact_run(tmp_path,monkeypatch):
    import runpy,time
    from pathlib import Path
    policy=runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/start.py'))['compact_policy']
    assert not set(policy()).intersection(('wall_limit','api_limit_usd','max_api_calls','max_revisions'))
    job=Job(tmp_path);job.accelerated=True
    bill=Ledger(job)
    monkeypatch.setattr(time,'monotonic',lambda:bill.start+86400.)
    for i in range(40):
        bill.book(str(i),'visual_final',100000,13000)
        bill.settle(str(i),dict(standard_usd=1.48,ceiling_usd=1.52))
    assert bill.stats()['cap_usd'] is None and bill.stats()['standard_usd']==pytest.approx(59.2)

def test_reserves_fit_multiple_corrections_in_five_dollars(tmp_path):
    job=Job(tmp_path);job.accelerated=True
    ledger=Ledger(job,4.85)
    for n in range(3):
        ledger.book(n,'author_p',119000,3100)
        ledger.settle(n,dict(standard_usd=1.2,ceiling_usd=1.22))
    for k,inp,out,spent in [('visual_critique',30000,3100,.17),('edit_new',21000,2450,.09),
            ('visual_critique',30000,3100,.17),('visual_final',39800,4000,.245),('isaac_review',26000,2100,.13)]:
        ledger.book(k,k,inp,ledger.fit_review(k,inp,out))
        ledger.settle(k,dict(standard_usd=spent,ceiling_usd=spent))
    assert ledger.stats()['ceiling_usd']==pytest.approx(4.465)
    with pytest.raises(Limit):ledger.reserve('blocked','isaac_review',35000,2100)
