"""Serve a local Isaac Sim installation or a pool of SSH/Docker workers."""
from pathlib import Path
import base64,fcntl,hashlib,io,json,os,re,shlex,subprocess,sys,time,threading,zipfile,zlib
from concurrent.futures import ThreadPoolExecutor
os.umask(0o077)
SOURCE=Path(__file__).resolve().parent
AREA=G=SOURCE.parent
HERE=G/'.runtime/isaac_sim'
Q=G/'.runtime/queue'
for folder in (HERE,Q):
 if folder.is_symlink():raise RuntimeError('Independent runtime required')
 folder.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(G/'src'))
from forma.settings import SSH_ALIAS

aliases = [h.strip() for h in os.getenv('FORMA_ISAAC_HOSTS','').split(',') if h.strip()]
if len(set(aliases)) != len(aliases) or any(not SSH_ALIAS.fullmatch(h) for h in aliases):
    raise ValueError('Use distinct SSH aliases for Isaac workers')
HOSTS = {f'worker-{i}': alias for i, alias in enumerate(aliases)} or {'local': None}
IMAGE = os.getenv('FORMA_ISAAC_IMAGE','')
LAUNCHER = os.path.expanduser(os.getenv('FORMA_ISAAC_PYTHON',''))
INDEX = int(os.getenv('FORMA_ISAAC_GPU',os.getenv('FORMA_GPU_INDEX','0')))
if INDEX < 0:
    raise ValueError('Invalid GPU index')
WORKER=(G/'workers/isaac.py').read_bytes()
def digest(data):return hashlib.sha256(data).hexdigest()
HASH=digest(WORKER)
def read(p):return json.loads(p.read_bytes())
assert read(AREA/'manifest.json')['gen']['workers/isaac.py']==HASH
REMOTE=base64.b64encode(zlib.compress((SOURCE/'runner.py').read_bytes(),9)).decode()
exec_code="import base64,zlib;exec(zlib.decompress(base64.b64decode('"+REMOTE+"')))"
lock=threading.Lock()
def log(*a):
 with lock:print(time.strftime('%F %T'),*a,flush=True)
def execute(host, args, data=b'', timeout=35):
    alias = HOSTS[host]
    if alias:
        args = ['ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                '-o','ConnectTimeout=9','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=4',
                alias,shlex.join(args)]
    proc = subprocess.run(args, input=data, capture_output=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError(f'{host} command failed ({proc.returncode}): ' +
                           proc.stderr.decode('utf-8','replace')[-500:])
    return proc.stdout

def choose(host):
    rows = execute(host, ['nvidia-smi','--query-gpu=index,uuid,name','--format=csv,noheader'])
    for line in rows.decode().splitlines():
        idx, device, name = (x.strip() for x in line.split(',',2))
        if int(idx) == INDEX and 'RTX' in name and re.fullmatch(r'GPU-[a-fA-F0-9-]{36}',device):
            return device
    raise RuntimeError(f'{host} needs an RTX device at the configured index')

def prepare():
    if not aliases:
        if not (os.path.isabs(LAUNCHER) and Path(LAUNCHER).is_file() and os.access(LAUNCHER,os.X_OK)):
            raise RuntimeError('Set FORMA_ISAAC_PYTHON to the standalone Isaac Sim python.sh')
        choose('local')
    elif not re.fullmatch(r'sha256:[a-f0-9]{64}',IMAGE):
        raise RuntimeError('Set FORMA_ISAAC_IMAGE to a local Docker image ID on the workers')

def command(host, key, req, gpu, name):
    common = [host,key,req,HASH,gpu]
    if not HOSTS[host]:
        return [sys.executable,'-B',str(SOURCE/'runner.py'),*common,'native',LAUNCHER,str(INDEX)]
    # Use a pinned, preinstalled image. Only scene data and the fixed worker cross SSH.
    return ['docker','run','--pull=never','--rm','--name',name,'--network','none',
            '--log-driver','none','--gpus','device='+gpu,'--cap-drop=ALL',
            '--security-opt','no-new-privileges','--shm-size=3g','--ulimit','core=0',
            '-e','OMNI_KIT_DISABLE_TELEMETRY=1','-i','--entrypoint',
            '/isaac-sim/kit/python/bin/python3',IMAGE,'-c',exec_code,*common,IMAGE,
            '/isaac-sim/python.sh','0']

def launch(host,folder,workid=None):
 start=time.monotonic()
 key=workid or folder.name
 assert re.fullmatch('[0-9a-f]{32}',key)
 data=(folder/'request.zip').read_bytes();req=digest(data)
 assert (folder/'ready').read_text()==req and len(data)<768*1024**2
 with zipfile.ZipFile(io.BytesIO(data))as z:cfg=json.loads(z.read('test.json'))
 assert cfg['worker']==HASH and cfg['mode']in ('full','portable','meter','pilot')
 gpu=choose(host)
 name='forma-'+key+'-'+str(time.time_ns())[-6:]
 log('begin',key,host,cfg['mode'],len(data))
 command_line=command(host,key,req,gpu,name)
 answer=execute(host,command_line,str(len(WORKER)).encode()+b'\n'+WORKER+data,timeout=2530)
 elapsed=round(time.monotonic()-start,3)
 with zipfile.ZipFile(io.BytesIO(answer))as z:
  assert len(answer)<512*1024**2 and sum(i.file_size for i in z.infolist())<1024**3
  assert z.testzip() is None and all(re.fullmatch(r'[A-Za-z0-9_]+\.(log|png|npz|json)',a) for a in z.namelist())
  meta=json.loads(z.read('transport.json'))
  assert meta['job']==key and meta['worker']==HASH and meta['received']==req and meta['scene']==cfg['sha256']
  assert meta['host']==host and meta['gpu']==str(0 if aliases else INDEX) and meta['image']==(IMAGE if aliases else 'native') and meta['mode']==cfg['mode']
  if meta['rc'] or 'error.json' in z.namelist() or 'result.json'not in z.namelist():
   f=HERE/('failure-'+name+'.zip');f.write_bytes(answer)
   log('technical-failure',key,host,meta.get('rc'),meta.get('error',''),str(f))
  else:
   out=json.loads(z.read('result.json'))
   assert out['worker_sha256']==HASH and out['mode']==cfg['mode'] and out['sha256']==cfg['sha256'] and out['status']=='DONE'
   log('validated',key,host,gpu,out['mode'],out['wall_s'],meta['wall_s'],elapsed,len(answer))
 return answer
def serve():
 with (Q/'lock').open('a')as lockfd,ThreadPoolExecutor(max_workers=len(HOSTS))as pool:
  log('awaiting-lock')
  fcntl.flock(lockfd,fcntl.LOCK_EX)
  log('acquired',HASH)
  live={};attempts={};backoff={};order=list(HOSTS)
  while True:
   for host,(future,work)in list(live.items()):
    if not future.done():continue
    live.pop(host)
    try:
     answer=future.result()
     if (work/'cancelled').exists():log('cancelled',work.name);continue
     temp=work/'reply.part';temp.write_bytes(answer)
     assert not (work/'reply.zip').exists()
     temp.replace(work/'reply.zip');log('committed',work.name,host,digest(answer))
     del answer
    except Exception as e:
     log('unavailable',host,work.name,repr(e)[:480])
     attempts[work]=attempts.get(work,0)+1
     backoff[host]=time.monotonic()+min(35,4*attempts[work])
   pending=[p.parent for p in sorted(Q.glob('*/ready'),key=lambda f:f.stat().st_mtime_ns)
            if re.fullmatch('[0-9a-f]{32}',p.parent.name)and not p.parent.is_symlink() and
            not (p.parent/'reply.zip').exists() and not (p.parent/'cancelled').exists() and
            p.parent not in [v[1] for v in live.values()]]
   for host in order[:]:
    if not pending:break
    if host in live or time.monotonic()<backoff.get(host,0):continue
    work=pending.pop(0)
    live[host]=(pool.submit(launch,host,work),work)
    order.remove(host);order.append(host)
   if not live and not pending and (HERE/'drain').exists():break
   b=Q/'heartbeat.isaac.part'
   b.write_text(json.dumps(dict(utc=time.time(),worker=HASH,status='busy' if live else 'idle',device='RTX pool' if aliases else 'Local RTX',
            active={k:v[1].name for k,v in live.items()},relay_base=0,relay_port=0,pid=os.getpid())))
   b.replace(Q/'heartbeat.json')
   time.sleep(.7)
  log('drained')
if __name__=='__main__':
    prepare()
    try:
        serve()
    finally:
        heartbeat=Q/'heartbeat.json'
        if heartbeat.exists() and read(heartbeat).get('pid')==os.getpid():
            heartbeat.unlink()
