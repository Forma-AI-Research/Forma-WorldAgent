"""No credentials, simulator or network access. Exercise failover and evidence."""
import json,time,hashlib,zipfile
from types import SimpleNamespace
import pytest
from forma import brain,interaction
from forma.common import dump
from workers import bridge

def test_limited_ports():
    assert [bridge.relay_port(45001,i) for i in range(5)]==[45001,45002,45003,45004,45001]
    assert bridge.relay_port(65535,37)==65535
    assert bridge.relay_port(0,3)==0
    with pytest.raises(ValueError):bridge.relay_port(65536,1)

def test_heartbeat_recovery_bound_to_worker(monkeypatch,tmp_path):
    monkeypatch.setattr(brain,'BASE',tmp_path)
    script=tmp_path/'workers/isaac.py';script.parent.mkdir();script.write_text('pass')
    dest=tmp_path/'.runtime/queue/heartbeat.json'
    base=43171
    assert brain.resolve_relay(base)==base
    hb=dict(status='idle',worker=brain.sha(script),utc=time.time(),relay_base=base,relay_port=base+1)
    dump(dest,hb)
    assert brain.resolve_relay(base)==base+1 and not brain.resolve_relay(0)
    for change in (dict(utc=time.time()-99),dict(worker='other'),dict(relay_port=base+4),
                    dict(relay_port=base-1),dict(relay_port='x'),dict(relay_base=base-1)):
        dump(dest,{**hb,**change})
        assert brain.resolve_relay(base)==base

def test_re_resolve_on_next_tls_attempt(monkeypatch):
    from forma.brain import Brain,MODEL,HOST
    sequence=[];ports=iter([44061,44062])
    monkeypatch.setenv('FORMA_TLS_PORT','44061')
    monkeypatch.setattr(brain,'resolve_relay',lambda base:next(ports))
    monkeypatch.setattr(time,'sleep',lambda t:None)
    def connect(addr,timeout):
        sequence.append(addr)
        if addr[1]==44061:raise TimeoutError('stale')
    monkeypatch.setattr(brain.socket,'create_connection',connect)
    class Stub:
        def __init__(self,hostname,port,timeout,context):
            assert hostname==HOST and port==443 and context.check_hostname and context.verify_mode
            self.sock=SimpleNamespace(settimeout=lambda t:None)
        def connect(self):self._create_connection(('example.invalid',0),10)
        def request(self,method,*args,**kwargs):sequence.append(method)
        def getresponse(self):
            return SimpleNamespace(status=200,will_close=False,read=lambda:json.dumps(dict(id=MODEL)))
        def close(self):pass
    monkeypatch.setattr(brain.http.client,'HTTPSConnection',Stub)
    _,e=Brain.ready('test fixture')
    assert e['relay_offset']==1 and e['preflight_tries']==2 and e['preflight_errors']==['TimeoutError']
    assert sequence==[('127.0.0.1',44061),('127.0.0.1',44062),'GET']

def test_reply_is_bound_to_request(monkeypatch,tmp_path):
    monkeypatch.setattr(bridge,'HERE',tmp_path)
    job='d'*32
    p=tmp_path/'work'/job/'result.zip'
    p.parent.mkdir(parents=True)
    row=dict(job=job,worker=bridge.sha(bridge.WORKER),received=hashlib.sha256(b'input').hexdigest())
    with zipfile.ZipFile(p,'w') as z:z.writestr('transport.json',json.dumps(row))
    assert bridge.process(None,job,b'input',None,None)==p.read_bytes()
    with pytest.raises(ValueError):bridge.process(None,job,b'other',None,None)

@pytest.mark.parametrize('name,accepts,valid',[('turn','no',True),('turn','yes',False),('wrong','no',False)])
def test_only_real_openings_need_an_interior(name,accepts,valid):
    action=dict(module='base',parent='body',child='turn',role='swivel',requires=[])
    p=dict(module='base',parent='body',children=[name],accepts=accepts)
    plan=dict(modules=[dict(id='shell'),dict(id='base',loose=['body'],installed=[],min_slides=0,min_hinges=1)],approximations=[])
    response=dict(actions=[action],assumptions=[],additions=[],structures=[],interiors=[p])
    if not valid:
        with pytest.raises(ValueError):interaction.resolve(plan,{},response)
    else:
        item=interaction.resolve(plan,{},response)['modules'][1]
        assert len(item['actions'])==1 and not item['interiors']
        assert response['interiors']==[p]  # Original inspection is retained.
