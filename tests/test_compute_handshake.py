"""Only retry dead SSH handshakes, never a dispatched computation."""
import io
import pytest
from forma import compute

class Process:
    def __init__(self,result):
        self.stdin=io.BytesIO();self.stdout=io.BytesIO(result)
    def wait(self,timeout=None):return 255
    def poll(self):return 255
    def terminate(self):pass

def test_handoff(monkeypatch):
    import select
    monkeypatch.setenv('FORMA_RENDER_HOST','render-worker')
    monkeypatch.setenv('FORMA_RENDER_ROOT','/srv/renderer')
    calls=[]
    def dead_twice(*args,**kwargs):
        p=Process(b'FORMA_READY\nremaining' if len(calls)==2 else b'')
        calls.append(p);return p
    monkeypatch.setattr(compute.subprocess,'Popen',dead_twice)
    monkeypatch.setattr(select,'select',lambda r,w,e,t:(r,[],[]))
    monkeypatch.setattr(compute.time,'sleep',lambda x:None)
    p=compute.connected(['test'])
    assert len(calls)==3 and p is calls[-1]
    assert all(q.stdin.closed and q.stdout.closed for q in calls[:-1])
    assert p.stdin.getvalue()==b'' and p.stdout.read()==b'remaining'
    p.stdin.close();p.stdout.close()
    monkeypatch.setattr(compute.subprocess,'Popen',lambda *a,**kw:Process(b'invalid\n'))
    with pytest.raises(ValueError):compute.connected(['test'])

def test_retry_cap(monkeypatch):
    import select
    monkeypatch.setenv('FORMA_RENDER_HOST','render-worker')
    monkeypatch.setenv('FORMA_RENDER_ROOT','/srv/renderer')
    calls=[]
    monkeypatch.setattr(compute.subprocess,'Popen',lambda *a,**kw:calls.append(1) or Process(b''))
    monkeypatch.setattr(select,'select',lambda r,w,e,t:(r,[],[]))
    monkeypatch.setattr(compute.time,'sleep',lambda x:None)
    with pytest.raises(RuntimeError):compute.connected(['test'])
    assert len(calls)==4
