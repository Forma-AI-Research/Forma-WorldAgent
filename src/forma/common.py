"""Job ownership and append-only, crash-safe evidence collection."""
import os, sys, json, hashlib, time, shutil, subprocess, signal, re, uuid
from datetime import datetime,timezone
from pathlib import Path

HERE=Path(__file__).resolve().parent
BASE=Path(os.environ.get('FORMA_BASE', HERE.parents[1])).resolve()
def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))
def encode(obj):
    return json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':'))
def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def sha_bytes(x):return hashlib.sha256(x).hexdigest()
def atomic(p,value):
    p=Path(p);p.parent.mkdir(exist_ok=True,parents=True)
    tmp=p.with_name('.'+p.name+'.'+uuid.uuid4().hex[:12]+'.tmp')
    data=value if isinstance(value,bytes) else value.encode('utf8')
    with tmp.open('xb') as h:
        h.write(data);h.flush();os.fsync(h.fileno())
    tmp.replace(p)
def dump(p,o):atomic(p,json.dumps(o,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def stamp():return datetime.now(timezone.utc).isoformat(timespec='milliseconds')
def clean(s):
    # Never put credentials or deployment paths into failure events.
    secret=os.environ.get('FORMA_API_KEY')
    if secret:s=str(s).replace(secret,'[redacted]')
    s=str(s).replace(str(BASE),'[project]')
    for name in ('FORMA_API_KEY_FILE','FORMA_RENDER_HOST','FORMA_RENDER_ROOT','FORMA_API_BASE'):
        value=os.getenv(name)
        if value:s=s.replace(value,'[private]')
    s=re.sub(r'\bsk-[A-Za-z0-9_-]+','[redacted]',str(s))
    return re.sub(r'(?i)Bearer\s+\S+','Bearer [redacted]',s)
def require(cond,text):
    if not cond:raise ValueError(str(text))
def stem(name):
    require(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,64}',name), f'Invalid identifier {name!r}')
    return name
class Hold(RuntimeError):pass

class Job:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.root.mkdir(parents=True,exist_ok=True)
        import threading
        self.mutex=threading.RLock()
        self.log=self.root/'events.jsonl'
        self.start=time.time()
        self.counter=0
        self.last_hash=''
        if self.log.exists():
            events=[json.loads(l) for l in self.log.read_text().splitlines() if l]
            if events:self.counter=events[-1]['seq'];self.last_hash=events[-1]['event_hash']
    def event(self,event,**kw):
        with self.mutex:return self._event(event,**kw)
    def _event(self,event,**kw):
        self.counter+=1
        row=dict(seq=self.counter,timestamp=stamp(),elapsed_s=round(time.time()-self.start,3),
                 event=event,parent_hash=self.last_hash,**kw)
        self.last_hash=row['event_hash']=sha_bytes(encode(row).encode())
        with self.log.open('a',encoding='utf8') as f:
            f.write(encode(row)+'\n')
            f.flush();os.fsync(f.fileno())
        print(row['timestamp'],event,clean(encode(kw))[:550],flush=True)
        atomic(self.root/'progress.json',encode(row))
    def process(self,label,argv,*,cwd=None,timeout=900,extra=None,fail=True):
        args=list(map(str,argv));cwd=Path(cwd or self.root)
        f=self.root/'logs'/('%05d_%s.log'%(self.counter+1,stem(label)))
        f.parent.mkdir(parents=True,exist_ok=True)
        env={k:v for k,v in os.environ.items() if k in ('PATH','LD_LIBRARY_PATH','HOME','NUMPY_MADVISE_HUGEPAGE','PXR_WORK_THREAD_LIMIT','MALLOC_ARENA_MAX','LANG','TMPDIR','OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','CUDA_VISIBLE_DEVICES','PYTHONPATH','FORMA_BASE','PYTHONNOUSERSITE')}
        env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',PYTHONUNBUFFERED='1')
        if 'forma.compute' in args:
            from .settings import RENDER_VARS
            if os.environ.get('FORMA_RENDER_HOST') and 'SSH_AUTH_SOCK' in os.environ:
                env['SSH_AUTH_SOCK']=os.environ['SSH_AUTH_SOCK']
            env.update({k:os.environ[k] for k in RENDER_VARS if k in os.environ})
        env.update(extra or {})
        self.event('tool.start',name=label,argv=[Path(a).name if os.path.isabs(a) else clean(a) for a in args],cwd=clean(cwd),log=str(f.relative_to(self.root)))
        with f.open('wb') as out:
            p=subprocess.Popen(args,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=out,
                               stderr=subprocess.STDOUT,start_new_session=True)
            try:rc=p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid,signal.SIGKILL);p.wait();rc=124
        self.event('tool.end',name=label,exit=rc,log_sha256=sha(f),bytes=f.stat().st_size)
        if rc and fail:raise RuntimeError(label+' failed: '+clean(f.read_text(errors='replace')[-3000:]))
        return rc,f
def safe_out(path,base):
    path=Path(path).resolve()
    if path==base or not path.is_relative_to(base):raise ValueError('path outside job')
    return path
