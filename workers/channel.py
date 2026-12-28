"""Server endpoint. Stdout is a framed SSH stream, never a shell command channel."""
from pathlib import Path
import time,sys,os,hashlib,json,uuid,fcntl,contextlib,signal
ROOT=Path(__file__).resolve().parents[1]
QUEUE=ROOT/'.runtime/queue'
QUEUE.mkdir(mode=0o700,parents=True,exist_ok=True)
inp=sys.stdin.buffer;out=sys.stdout.buffer
def send(meta,b=b''):
    out.write(json.dumps({**meta,'size':len(b),'sha256':hashlib.sha256(b).hexdigest()}).encode()+b'\n')
    if b:out.write(b)
    out.flush()
def actual(f):return hashlib.sha256(f.read_bytes()).hexdigest()
@contextlib.contextmanager
def guard(seconds):
    """Release the queue lock even when sshd still holds a dead pipe open."""
    def expired(_signum,_frame):
        raise TimeoutError('bridge heartbeat expired')
    old=signal.signal(signal.SIGALRM,expired)
    try:
        signal.alarm(seconds)
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM,old)
def read():
    h=inp.readline(4000)
    if not h:raise EOFError('bridge disconnected')
    m=json.loads(h)
    if not 0<=m['size']<512*1024**2:raise ValueError('invalid packet')
    b=inp.read(m['size'])
    if len(b)!=m['size'] or hashlib.sha256(b).hexdigest()!=m['sha256']:raise ValueError('transfer integrity')
    return m,b
def serve():
    with (QUEUE/'lock').open('a') as fd:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        send(dict(op='welcome',worker=actual(ROOT/'workers/isaac.py')))
        with guard(20):info,_=read()
        if info['op']!='ready' or info['worker']!=actual(ROOT/'workers/isaac.py'):
            raise ValueError('different verification worker')
        base=info.get('relay_base',0)
        port=info.get('relay_port',base)
        if not (type(base)==type(port)==int and
                ((base==port==0) or (1<=base<=port<=min(base+3,65535)))):
            raise ValueError('unapproved relay')
        def beat(status):
            p=QUEUE/'heartbeat.part'
            p.write_text(json.dumps(dict(utc=time.time(),worker=info['worker'],status=status,device=info.get('device',''),
                         relay_base=base,relay_port=port,pid=os.getpid())))
            p.replace(QUEUE/'heartbeat.json')
        while True:
            beat('idle')
            work=None
            for f in sorted(QUEUE.glob('*/ready')):
                d=f.parent
                if (d/'reply.zip').exists() or (d/'cancelled').exists():continue
                if d.is_symlink() or not d.name.isalnum() or len(d.name)!=32:continue
                work=d;break
            if work is None:
                with guard(55):
                    send(dict(op='tick'))
                    m,_=read()
                if m['op']=='finish':return
                time.sleep(1.7);continue
            req=(work/'request.zip').read_bytes()
            if hashlib.sha256(req).hexdigest()!=(work/'ready').read_text():raise ValueError('invalid request hash')
            with guard(180):send(dict(op='run',job=work.name),req)
            del req
            while True:
                with guard(180):m,data=read()
                if m['op']=='tick':beat('busy');continue
                if m['op']!='result' or m['job']!=work.name:raise ValueError('unmatched result')
                p=work/'reply.part';p.write_bytes(data)
                p.replace(work/'reply.zip');send(dict(op='accepted',job=work.name))
                del data;break
def watch_forward(base,port,digest):
    """Liveness of just one encrypted TCP forward. No queue lock or tasks."""
    import select
    if not (1<=base<=port<=min(65535,base+3) and digest==actual(ROOT/'workers/isaac.py')):
        raise ValueError('unexpected relay identity')
    path=QUEUE/('relay-%d-%d.json'%(base,port))
    owner=uuid.uuid4().hex
    tmp=path.with_suffix('.'+owner+'.part')
    data=dict(relay_base=base,relay_port=port,worker=digest,owner=owner,pid=os.getpid())
    print('forward ready',base,port,flush=True)
    try:
        while True:
            tmp.write_text(json.dumps(dict(data,utc=time.time())))
            tmp.replace(path)
            if select.select([inp],[],[],5.)[0]:
                # Only EOF is valid. There is no application protocol here.
                if os.read(inp.fileno(),1):raise ValueError('unexpected relay input')
                return
    finally:
        tmp.unlink(missing_ok=True)
        with contextlib.suppress(OSError,ValueError):
            if json.loads(path.read_bytes()).get('owner')==owner:path.unlink()

if __name__=='__main__':
    if len(sys.argv)==1:serve()
    elif len(sys.argv)==5 and sys.argv[1]=='--forward':
        watch_forward(int(sys.argv[2]),int(sys.argv[3]),sys.argv[4])
    else:raise SystemExit('unexpected arguments')
