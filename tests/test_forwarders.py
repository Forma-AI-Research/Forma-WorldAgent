"""Offline failures of encrypted model connections and the separate RTX stream."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import hashlib, json, time, threading
import pytest
from forma import brain
from forma.common import Job,dump,read
from workers import bridge

def test_separate_ssh_processes(monkeypatch):
    monkeypatch.setattr(bridge,'REMOTE','controller')
    monkeypatch.setattr(bridge,'ROOT','/srv/project')
    assert bridge.relay_lanes(0)==[]
    assert bridge.relay_lanes(65535)==[[65535]]
    assert bridge.relay_lanes(45501)==[[45501,45503],[45502,45504]]
    assert bridge.relay_lanes(65534)==[[65534],[65535]]
    for port in (45501,45502,45503,45504):
        args=bridge.tunnel_command(45501,port)
        assert args[args.index('-R')+1]=='127.0.0.1:%d:api.openai.com:443'%port
        assert '--forward' in args[-1] and 'ControlPath=none' in args
    assert '.runtime/python' in bridge.worker_command()[-1]
    assert '.runtime/python' in bridge.tunnel_command(45501,45501)[-1]
    assert '-R' not in bridge.worker_command() and '--forward' not in bridge.worker_command()[-1]
    with pytest.raises(ValueError):bridge.tunnel_command(45501,45507)

def test_tunnels_have_distinct_lifetimes(monkeypatch):
    ready=threading.Barrier(3,timeout=4.)
    exited=[]
    def run(base,lane,stop):
        ready.wait()
        assert stop.wait(6.)
        exited.append(lane[0])
    monkeypatch.setattr(bridge,'keep_tunnel',run)
    with bridge.forwarders(45101):
        ready.wait()
        for _ in range(4):
            try:raise EOFError('test close')
            except EOFError:pass
        assert not exited
    assert sorted(exited)==[45101,45102]

def test_pinned_relay_markers_and_rotation(tmp_path,monkeypatch):
    monkeypatch.setattr(brain,'BASE',tmp_path)
    worker=tmp_path/'workers/isaac.py';worker.parent.mkdir();worker.write_bytes(b'fixture')
    q=tmp_path/'.runtime/queue';q.mkdir(parents=True)
    def mark(k,**fields):
        data=dict(relay_base=41111,relay_port=k,utc=time.time(),worker=brain.sha(worker))
        dump(q/('relay-41111-%s.json'%k),dict(data,**fields))
    for k in range(41111,41114):mark(k)
    assert brain.active_relays(41111)==[41111,41112,41113]
    assert brain.choose_relay(41111,7,None)==41112
    assert brain.choose_relay(41111,0,41112)==41113
    assert brain.choose_relay(41111,6,41113)==41111
    for change in [dict(relay_port=41111),dict(relay_base=41113),dict(utc=time.time()-44),dict(worker='x')]:
        mark(41112,**change)
        assert brain.active_relays(41111)==[41111,41113]
    mark(41111,utc='invalid');mark(41113,utc=0.)
    mark(41115)
    assert brain.active_relays(41111)==[] and brain.choose_relay(41111,0,None)==41111

def test_interrupted_events_are_not_output(tmp_path,monkeypatch):
    secret='x'*44
    monkeypatch.delenv('FORMA_API_KEY_FILE',raising=False)
    monkeypatch.setenv('FORMA_API_KEY',secret)
    monkeypatch.setenv('FORMA_TLS_PORT','46601')
    monkeypatch.setattr(brain,'_route',threading.local())
    class Stream:
        status=200
        def getheader(self,*a):return 'text/event-stream'
        def __iter__(self):
            yield b'data: {"type":"response.output_text.delta","delta":"discard_this"}\n'
            yield b'\n'
    stream=SimpleNamespace(getresponse=lambda:Stream(),request=lambda *a,**k:None,close=lambda:None)
    monkeypatch.setattr(brain.Brain,'ready',lambda token:(stream,dict(relay_offset=2)))
    with pytest.raises(brain.InterruptedStream) as e:brain.Brain.request(b'{}')
    assert brain._route.avoid==46603 and e.value.evidence['received_events']==1
    assert 'discard_this' not in str(e.value)
    assert secret not in str(e.value)

def response(k):
    return dict(id='opaque'+str(k),status='completed',model=brain.MODEL,
        usage=dict(input_tokens=12,output_tokens=3,input_tokens_details=dict(cached_tokens=0,cache_write_tokens=0)),
        output=[dict(type='message',content=[dict(type='output_text',text='ready')])])

def test_partial_wave_after_parallel_disconnect(tmp_path,monkeypatch):
    job=Job(tmp_path);job.accelerated=True
    ai=brain.Brain(job)
    counts={};lock=threading.Lock();peak=0;running=0
    initial=threading.Barrier(6,timeout=5)
    def req(raw):
        nonlocal peak,running
        row=json.loads(raw)
        assert row['store'] is False and row['model']==brain.MODEL
        index=hashlib.sha256(raw).hexdigest()
        with lock:
            n=counts[index]=counts.get(index,0)+1
        if n==1:
            initial.wait()
            raise brain.InterruptedStream(dict(relay_offset=0),3,5,'connection interrupted')
        with lock:
            running+=1
            peak=max(peak,running)
        threading.Event().wait(.011)
        with lock:running-=1
        if n==2 and int(index[0],16)<10:raise OSError('connection interrupted again')
        return response(index)
    monkeypatch.setattr(brain.time,'sleep',lambda _:None)
    monkeypatch.setattr(ai,'request',req)
    with ThreadPoolExecutor(6) as pool:
        assert list(pool.map(lambda i:ai.ask('author_part'+str(i),'fixture'+str(i)),range(6)))==['ready']*6
    assert 1<=peak<=2 and len(counts)==6 and max(counts.values())<=3
    rows=[json.loads(x)for x in job.log.read_bytes().splitlines()]
    summary=read(tmp_path/'billing.json')
    assert len(summary['ambiguous'])==sum(x-1 for x in counts.values()) and not summary['active']
    assert sum(r.get('received_events')==3 for r in rows)==6
    assert len({r['id'] for r in rows if r['event']=='api.end'})==6
    assert ai.stats()['fresh_calls']==6 and summary['unresolved_usd']>0

@pytest.mark.parametrize('code',['credit_balance_exhausted','insufficient_quota','billing_hard_limit_reached'])
def test_balance_error_separate_from_disconnect(code):
    value=json.dumps(dict(error=dict(code=code,message='testSecret')))
    with pytest.raises(brain.RemoteError,match=code) as e:
        brain.rejection(value,'testSecret')
    assert 'testSecret' not in str(e.value)
    message=brain.rejection(json.dumps(dict(error=dict(code='rate_limit_exceeded',message='busy'))),'testSecret')
    assert message=='busy'

@pytest.mark.parametrize('label,limit',[('author_module',3),('layout',3),('visual_final',2),('edit_piece',2)])
def test_retry_counts_remain_finite(tmp_path,monkeypatch,label,limit):
    job=Job(tmp_path);job.accelerated=True
    api=brain.Brain(job)
    events=[]
    def lost(payload):events.append(payload);raise OSError('truncated')
    monkeypatch.setattr(api,'request',lost)
    monkeypatch.setattr(brain.time,'sleep',lambda t:None)
    with pytest.raises(OSError):api.ask(label,'x')
    assert len(set(events))==1 and len(events)==limit
    bill=read(tmp_path/'billing.json')
    assert len(bill['ambiguous'])==limit and not bill['active']
    assert api.stats()['calls']==0
